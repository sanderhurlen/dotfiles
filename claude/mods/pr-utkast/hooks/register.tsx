// pr-utkast — the review drafts a fleet agent writes (`wr draft`), above the prompt: one
// line per PR with its summary, buttons to switch the vote and to post, and a pane to pick
// which comments and answers go out, each answer under the thread it is to; /post and /utkast do the same from the prompt. A group has «Post alle»
// (p), asked once; a posted PR is a ✓ row that goes 10 s after it was posted from here. The PRs come from
// the session's directory: fleet's worktree fleet-pr-<id>-review (or -rereview, or -fix) for one PR,
// a group's directory with .fleet.json for several, else the session's name (a fix may run in the
// worktree that already has the branch); `/utkast <id>` binds one by hand, in that directory
// only. Read again at every start and turn, so a value left from another session shows nothing here.
// While something is under way for a PR (posting, saving, fetching threads) the row says so in place of its buttons.
// When fleet closes the session it says so in ~/.cache/fleet/closing/<session id> a moment before; the band shows it.
// Everything about a draft — where it lives, what it says, posting it — is `wr`'s; this
// only shows what `wr draft --line` reports and runs `wr`.

import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { Asked, Draft, Pr } from '../types'

// the tags decline what earlier versions stored, which outlives a reload (prs-2: a single PR has its repo)
const prs = atom({ plugin: 'pr-utkast', key: 'prs' } as const, [], { shape: 'prs-2' })
const bound = atom({ plugin: 'pr-utkast', key: 'bound' } as const, { cwd: '', ids: [] }) // /utkast <id>, where
const drafts = atom({ plugin: 'pr-utkast', key: 'drafts' } as const, [], { shape: 'drafts-3' })
const confirming = atom({ plugin: 'pr-utkast', key: 'confirming' } as const, null)
const paneFor = atom({ plugin: 'pr-utkast', key: 'paneFor' } as const, null)
const asked = atom({ plugin: 'pr-utkast', key: 'asked' } as const, null) // the threads of the PR in the pane
const gone = atom({ plugin: 'pr-utkast', key: 'gone' } as const, []) // PRs posted from here a while ago: no row
const doing = atom({ plugin: 'pr-utkast', key: 'doing' } as const, {}) // PR id → «poster …»
const closing = atom({ plugin: 'pr-utkast', key: 'closing' } as const, '')

const CLOSING_FOR = 60_000 // a note older than this is left from a fleet that was killed
const GONE_AFTER = 10_000

const PANE = 'pr-utkast'
const POSTING = 'poster …'
const FLEET_DRAFT = /fleet-pr-(\d+)-(?:(?:re)?review|fix)/
const VOTES = [
  ['approve', 'approve', 'a'],
  ['suggestions', 'forslag', 'f'],
  ['wait', 'vent', 'v'],
  ['reject', 'reject', 'r'],
] as const

type Line = {
  line: string
  posted: boolean
  vote: string
  summary: string
  questions: string[]
  comments: { where: string; text: string; skip: boolean }[]
  threads: { thread: number; text: string; skip: boolean; resolve: boolean }[]
}

async function wr($: EngineInterface, args: string[]) {
  const { exitCode, stdout, stderr } = await $.process.run(['wr', ...args], { timeoutMs: 60_000 })

  return { isOk: exitCode === 0, text: (exitCode === 0 ? stdout : stderr || stdout).trim() }
}

// text on PR id's row while fn runs, gone when it's over, also when it fails
async function during<T>($: EngineInterface, id: number, text: string, fn: () => Promise<T>) {
  await update($, doing, now => ({ ...now, [id]: text }))
  try {
    return await fn()
  } finally {
    await update($, doing, now => Object.fromEntries(Object.entries(now).filter(([key]) => key !== String(id))))
  }
}

// fleet's note that it's closing this session, '' when there is none
async function farewell($: EngineInterface, path: string) {
  let text = ''
  try {
    if (await $.fs.exists(path)) {
      const note = JSON.parse(await $.fs.read(path)) as { at: number; text: string }
      text = (await $.clock.now()) - note.at < CLOSING_FOR ? note.text : ''
    }
  } catch {
    // gone between the two: nothing is being closed
  }
  if (text !== (await read($, closing))) {
    await update($, closing, () => text)
  }
}

// the name fleet gave this session, '' when it has none
async function sessionName($: EngineInterface) {
  try {
    const id = await $.session.id()
    const { stdout } = await $.process.run(['claude', 'agents', '--json'], { timeoutMs: 10_000 })
    const agents = JSON.parse(stdout) as { sessionId?: string; name?: string }[]

    return agents.find(a => a.sessionId === id)?.name ?? ''
  } catch {
    return ''
  }
}

// the PRs this session writes drafts for: a group's .fleet.json, else the PR in fleet's worktree or session name
async function find($: EngineInterface): Promise<Pr[]> {
  const cwd = await $.session.cwd()
  try {
    const manifest = JSON.parse(await $.fs.read(`${cwd}/.fleet.json`)) as { prs: Pr[] }

    return manifest.prs
  } catch {
    const found = FLEET_DRAFT.exec(cwd) ?? FLEET_DRAFT.exec(await sessionName($))
    // fleet's worktrees sit in the clone: <clone>/.claude/worktrees/fleet-pr-<id>-…
    const clone = /([^/]+)\/\.claude\/worktrees\//.exec(cwd)

    return found ? [{ id: Number(found[1]), repo: clone?.[1] ?? '' }] : []
  }
}

// the PRs of this directory, and those bound by hand while in it
async function locate($: EngineInterface) {
  const cwd = await $.session.cwd()
  const found = await find($)
  const { cwd: at, ids } = await read($, bound)
  const extra = at === cwd ? ids.filter(id => !found.some(p => p.id === id)).map(id => ({ id, repo: '' })) : []
  await update($, prs, () => [...found, ...extra])
}

async function refresh($: EngineInterface) {
  await locate($)
  const out: Draft[] = []
  for (const pr of await read($, prs)) {
    const { isOk, text } = await wr($, ['draft', String(pr.id), '--line'])
    const found = isOk ? (JSON.parse(text) as Line | null) : null
    if (found) {
      out.push({
        id: pr.id,
        repo: pr.repo,
        line: found.line,
        isPosted: found.posted,
        vote: found.vote,
        comments: found.comments.map(c => ({ where: c.where, text: c.text, isSkipped: c.skip })),
        threads: found.threads.map(t => ({ id: t.thread, text: t.text, isSkipped: t.skip, isResolved: t.resolve })),
        summary: found.summary,
        questions: found.questions,
      })
    }
  }
  await update($, drafts, () => out)
}

// one `wr draft` change on PR id, then the redraw; a refusal shows as a toast
async function edit($: EngineInterface, id: number, args: string[]) {
  await during($, id, 'lagrer …', async () => {
    const { isOk, text } = await wr($, ['draft', String(id), ...args])
    if (!isOk) {
      $.ui.toast(text)
    }
    await refresh($)
  })
}

// the pane for PR id; what its threads say is fetched after it opens, so it never waits for Azure
async function openPane($: EngineInterface, d: Draft, name: string) {
  await update($, paneFor, () => d.id)
  await $.ui.open({ id: PANE, title: `${name} utkast` })
  if (d.threads.length > 0) {
    const { isOk, text } = await during($, d.id, 'henter tråder …', () => wr($, ['threads', String(d.id), '--json']))
    if (isOk) {
      await update($, asked, () => ({ pr: d.id, threads: JSON.parse(text) as Asked[] }))
    } else {
      $.ui.toast(text)
    }
  }
}

async function post($: EngineInterface, id: number) {
  if ((await read($, doing))[id] === POSTING) {
    return { isOk: false, text: `!${id} postes allerede` }
  }
  const result = await during($, id, POSTING, async () => {
    await update($, confirming, () => null)
    const answer = await wr($, ['post', String(id)])
    await refresh($)

    return answer
  })
  if (result.isOk) {
    // the ✓ row stays a moment, then the band tidies itself
    void $.clock.sleep(GONE_AFTER).then(() => update($, gone, ids => [...ids, id]))
  }

  return result
}

// every draft not yet posted, one after the other; one toast line per PR
async function postAll($: EngineInterface, ids: number[]) {
  const lines = []
  await update($, doing, now => ({ ...now, ...Object.fromEntries(ids.map(id => [id, 'i kø …'])) }))
  for (const id of ids) {
    const { isOk, text } = await post($, id)
    lines.push(isOk ? `✓ !${id}` : `✗ !${id}: ${text}`)
  }
  $.ui.toast(lines.join('\n'))
}

// the PR a command means: the one given, else the only one
async function pick($: EngineInterface, args: string): Promise<number | string> {
  const given = args.trim().replace(/^!/, '')
  if (/^\d+$/.test(given)) {
    return Number(given)
  }
  const ids = (await read($, prs)).map(p => p.id)
  if (ids.length === 1 && ids[0] !== undefined) {
    return ids[0]
  }

  return ids.length === 0 ? 'Ingen PR i denne økta — /utkast <id>.' : `Hvilken? ${ids.map(i => `!${i}`).join(', ')}`
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    await $.command.register({ name: 'post', description: 'Post review-utkastet til PR-en; /post <id> i en gruppe' })
    await $.command.register({ name: 'utkast', description: 'Vis review-utkastene; /utkast <id> velger PR' })
    await update($, doing, () => ({})) // a reload cut off what was under way
    await refresh($)
    const note = `${await $.env.get('HOME')}/.cache/fleet/closing/${await $.session.id()}`
    $.clock.every(500, () => farewell($, note))

    return next(e)
  })

  // the agent writes and rewrites the drafts during its turns
  on('turn.complete', async ($, e, next) => {
    await refresh($)

    return next(e)
  })

  on('command.run', { command: 'utkast' }, async ($, e) => {
    const given = e.args.trim().replace(/^!/, '')
    if (/^\d+$/.test(given) && !(await read($, prs)).some(p => p.id === Number(given))) {
      const cwd = await $.session.cwd()
      await update($, bound, b => ({ cwd, ids: b.cwd === cwd ? [...b.ids, Number(given)] : [Number(given)] }))
      await refresh($)
    }
    const ids = /^\d+$/.test(given) ? [Number(given)] : (await read($, prs)).map(p => p.id)
    if (ids.length === 0) {
      return { text: 'Ingen PR i denne økta — /utkast <id>.' }
    }
    const texts = await Promise.all(ids.map(async id => (await wr($, ['draft', String(id)])).text))

    return { text: texts.join('\n\n') }
  })

  on('command.run', { command: 'post' }, async ($, e) => {
    const id = await pick($, e.args)
    if (typeof id === 'string') {
      return { text: id }
    }
    const { isOk, text } = await post($, id)

    return isOk ? { text, context: [`Jeg postet review-utkastet: ${text}`] } : { text }
  })

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    const ending = await read($, closing)
    if (ending) {
      const { Text } = $.ui.resolve(e)

      return <Text color="yellow">🧹 {ending}</Text>
    }
    const list = await read($, drafts)
    if (e.props.hasSurvey || list.length === 0) {
      return next(e)
    }
    const { Box, Button, Text } = $.ui.resolve(e)
    const asking = await read($, confirming)
    const hidden = await read($, gone)
    const shown = list.filter(d => !(d.isPosted && hidden.includes(d.id)))
    if (shown.length === 0) {
      return next(e)
    }
    const isOne = shown.length === 1 // hotkeys only where they can't clash
    const busy = await read($, doing)
    const open = shown.filter(d => !d.isPosted && !busy[d.id])
    const names = (ds: typeof list) => ds.map(d => (d.repo ? `!${d.id} ${d.repo}` : `!${d.id}`)).join(', ')

    // one row per PR: its name (opens the PR, o), then short buttons; the vote and the comments say
    // what the draft's line would. The vote is one button that steps through VOTES.
    return (
      <Box flexDirection="column">
        {asking === 'all' ? (
          <Box key="all" gap={1}>
            <Box flexShrink={1} flexGrow={1}>
              <Text color="yellow" wrap="truncate-end">[y/n] Post på {names(open)}?</Text>
            </Box>
            <Box flexShrink={0} gap={1}>
              <Button key="yes-all" label="Post alle" hotkey="y" onPress={() => postAll($, open.map(d => d.id))} />
              <Button key="no-all" label="Avbryt" hotkey="n" onPress={() => update($, confirming, () => null)} />
            </Box>
          </Box>
        ) : open.length > 1 ? (
          <Box key="all" gap={1}>
            <Box flexGrow={1} />
            <Button key="post-all" label={`Post alle (${open.length})`} hotkey="p" onPress={() => update($, confirming, () => 'all' as const)} />
          </Box>
        ) : null}
        {shown.map(d => {
          const name = d.repo ? `!${d.id} ${d.repo}` : `!${d.id}`
          if (d.isPosted) {
            return <Text key={`line-${d.id}`} dimColor wrap="truncate-end">✓ {name} postet</Text>
          }
          if (busy[d.id]) {
            return (
              <Box key={`line-${d.id}`} gap={1}>
                <Box flexShrink={1} flexGrow={1}>
                  <Text wrap="truncate-end">📝 <Text color="cyan">{name}</Text></Text>
                </Box>
                <Box flexShrink={0}>
                  <Text color="yellow">⏳ {busy[d.id]}</Text>
                </Box>
              </Box>
            )
          }
          if (asking === d.id) {
            return (
              <Box key={`line-${d.id}`} gap={1}>
                <Box flexShrink={1} flexGrow={1}>
                  <Text color="yellow" wrap="truncate-end">[y/n] Post på {name}: {d.line}?</Text>
                </Box>
                <Box flexShrink={0} gap={1}>
                  <Button
                    key={`yes-${d.id}`}
                    label="Post"
                    hotkey="y"
                    onPress={async () => {
                      const { text } = await post($, d.id)
                      $.ui.toast(text)
                    }}
                  />
                  <Button key={`no-${d.id}`} label="Avbryt" hotkey="n" onPress={() => update($, confirming, () => null)} />
                </Box>
              </Box>
            )
          }
          const at = VOTES.findIndex(([vote]) => vote === d.vote)
          const [nextVote] = VOTES[(at + 1) % VOTES.length] ?? VOTES[0]
          // a fix on my own PR: answers in its threads, nothing to vote on
          const isAnswers = d.vote === 'none' && d.comments.length === 0 && d.threads.length > 0
          const voteLabel = VOTES[at]?.[1] ?? 'stemme'

          return (
            <Box key={`line-${d.id}`} gap={1}>
              <Box flexShrink={1} flexGrow={1}>
                <Button key={`open-${d.id}`} hotkey={isOne ? 'o' : undefined} onPress={() => wr($, ['open', String(d.id)])}>
                  <Text wrap="truncate-end">📝 <Text color="cyan">{name}</Text></Text>
                </Button>
              </Box>
              <Box flexShrink={0} gap={1}>
                <Button
                  key={`post-${d.id}`}
                  label="Post"
                  hotkey={isOne ? 'p' : undefined}
                  onPress={() => update($, confirming, () => d.id)}
                />
                <Button
                  key={`comments-${d.id}`}
                  hotkey={isOne ? 'k' : undefined}
                  onPress={() => openPane($, d, name)}
                >
                  <Text>{isAnswers ? `💬${d.threads.length} svar` : `💬${d.comments.length + d.threads.length}`}</Text>
                </Button>
                {isAnswers ? null : (
                  <Button key={`vote-${d.id}`} hotkey={isOne ? 's' : undefined} onPress={() => edit($, d.id, ['--vote', nextVote])}>
                    <Text>{voteLabel} ▸</Text>
                  </Button>
                )}
              </Box>
            </Box>
          )
        })}
      </Box>
    )
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Button, Text } = $.ui.resolve(e)
    const id = await read($, paneFor)
    const d = (await read($, drafts)).find(one => one.id === id)
    if (d === undefined) {
      return <Text dimColor>Ingen utkast.</Text>
    }
    const from = await read($, asked)
    const said = from?.pr === d.id ? from.threads : []
    const busy = (await read($, doing))[d.id]

    return (
      <Box flexDirection="column" gap={1}>
        {busy ? <Text color="yellow">⏳ {busy}</Text> : null}
        {d.summary ? <Text>{d.summary}</Text> : null}
        {d.questions.map((q, i) => (
          <Text key={`question-${i + 1}`} color="yellow">? {q}</Text>
        ))}
        {d.comments.length + d.threads.length === 0 ? (
          <Text dimColor>Ingen kommentarer i utkastet.</Text>
        ) : (
          <Text dimColor>Trykk på en kommentar eller et svar for å ta det med eller hoppe over det.</Text>
        )}
        {d.comments.map((c, i) => (
          <Button key={`comment-${i + 1}`} onPress={() => edit($, d.id, ['--skip', String(i + 1)])}>
            {c.isSkipped ? '[ ] ' : '[x] '}
            <Text color="cyan">{c.where}</Text> <Text dimColor={c.isSkipped}>{c.text}</Text>
          </Button>
        ))}
        {d.threads.map(t => {
          const thread = said.find(one => one.id === t.id)

          return (
            <Box key={`thread-${t.id}`} flexDirection="column">
              <Text color="cyan">{thread?.where ?? `tråd ${t.id}`}</Text>
              {(thread?.comments ?? []).map((c, i) => (
                <Text key={`said-${t.id}-${i + 1}`} dimColor>│ {c.who}: {c.text}</Text>
              ))}
              {t.text ? (
                <Button key={`reply-${t.id}`} onPress={() => edit($, d.id, ['--skip-reply', String(t.id)])}>
                  {t.isSkipped ? '[ ] ' : '[x] '}
                  <Text dimColor={t.isSkipped}>{t.text}</Text>
                </Button>
              ) : null}
              {t.isSkipped ? null : t.text ? (
                <Button key={`resolve-${t.id}`} onPress={() => edit($, d.id, ['--resolve', String(t.id)])}>
                  {t.isResolved ? '[x] ' : '[ ] '}lukk tråden som fikset
                </Button>
              ) : (
                <Text>→ lukkes som fikset, uten svar</Text>
              )}
            </Box>
          )
        })}
      </Box>
    )
  })
}
