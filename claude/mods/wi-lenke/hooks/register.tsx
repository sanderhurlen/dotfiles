// wi-lenke — the work item this session works on, above the prompt:
//   🎫 #<id> <title>  ← #<parent> <title>      [!<pr>] [↑#<parent>] [åpne]
// o opens the item, u its parent, p its PR (the newest). The model gets the same beside the next
// prompt whenever it changes. The id comes from the checkout the way fleet reads it (worktree folder
// or branch: fleet-<id>, t<id>, feat/<id>-…, Claude's worktree-fleet-<id>); not on a release branch.
// In a PR's worktree (fleet-pr-<id>-…, pr-<id>-…) the number is the PR's, so the row is the PR's:
//   🔀 !<pr> <title>  <repo>      [åpne]
// from `wr title <id> --json`. `/wi <id>` picks one by hand, `/wi`
// alone opens a picker over my open items. Everything about an item is `wi title <id> --json`'s;
// it is looked up again when the id changes, after a command that may have changed it (git push,
// az repos pr, wi), and at the latest every STALE ms.

import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { Choice, Item, Link, LinkedPr, PrHere } from '../types'

// the tag declines what earlier versions stored (no fetchedAt)
const item = atom({ plugin: 'wi-lenke', key: 'item' } as const, null, { shape: 'item-3' })
const prHere = atom({ plugin: 'wi-lenke', key: 'pr' } as const, null, { shape: 'pr-1' })
const isStale = atom({ plugin: 'wi-lenke', key: 'isStale' } as const, false)
const loading = atom({ plugin: 'wi-lenke', key: 'loading' } as const, '') // «henter #9006 …», only for what I asked for
const told = atom({ plugin: 'wi-lenke', key: 'told' } as const, '')
const choices = atom({ plugin: 'wi-lenke', key: 'choices' } as const, null, { shape: 'choices-1' })
const here = atom({ plugin: 'wi-lenke', key: 'here' } as const, null)

const STALE = 5 * 60_000
// as bin/fleet's TREE_ID, PR_ID and PR_TREE; a release branch's numbers are a version
const TREE_ID = /(?:^t?|(?<!\bpr)[-_/+])(\d{3,6})(?=$|[-_/+.])/
const PR_ID = /(?:^|[-_/+])(?:pr[-_]?|fleet-review)(\d{3,6})(?=$|[-_/+.])/
const PR_TREE = /fleet-(?:pr-\d+-[a-z][a-z-]*|review\d+|pr\d+)$/
const RELEASE = /^(release|hotfix|v\d)/
// commands that may link a PR or change the item
const CHANGES = /\bgit\s+push\b|\baz\s+repos\s+pr\b|\bwi\s+(set|link|new|comment|close)\b|\bwr\b/
const CHECKOUT = 'checkout'

type Found = Link & { parent: Link | null; prs: LinkedPr[] }

async function run($: EngineInterface, argv: string[]) {
  const { exitCode, stdout } = await $.process.run(argv, { timeoutMs: 30_000 })

  return exitCode === 0 ? stdout.trim() : ''
}

// the item's or the PR's id in the checkout's folder name, else its branch
async function fromCheckout($: EngineInterface): Promise<{ id: number | null; pr: number | null; isPrTree: boolean }> {
  const top = (await run($, ['git', 'rev-parse', '--show-toplevel'])) || (await $.session.cwd())
  const dir = top.split('/').pop() ?? ''
  const isPrTree = PR_TREE.test(dir)
  const dirPr = PR_ID.exec(dir)
  if (dirPr || isPrTree) {
    return { id: null, pr: dirPr ? Number(dirPr[1]) : null, isPrTree }
  }
  const branch = await run($, ['git', 'branch', '--show-current'])
  const branchPr = TREE_ID.test(dir) ? null : PR_ID.exec(branch)
  if (branchPr) {
    return { id: null, pr: Number(branchPr[1]), isPrTree }
  }
  const found = TREE_ID.exec(dir) ?? (RELEASE.test(branch) ? null : TREE_ID.exec(branch))

  return { id: found ? Number(found[1]) : null, pr: null, isPrTree }
}

async function lookUp($: EngineInterface, id: number): Promise<Found | null> {
  try {
    return JSON.parse(await run($, ['wi', 'title', String(id), '--json'])) as Found
  } catch {
    return null
  }
}

// set the item, looking it up in ADO only when it's another, or stale (or isForced)
async function show($: EngineInterface, id: number | null, isPinned: boolean, isPrTree: boolean, isForced = false) {
  const now = await read($, item)
  if (id === null) {
    await update($, item, () => null)
    return
  }
  const clock = await $.clock.now()
  const isSame = now?.id === id
  if (isSame && !isForced && !(await read($, isStale)) && clock - now.fetchedAt < STALE) {
    if (now.isPinned !== isPinned || now.isPrTree !== isPrTree) {
      await update($, item, () => ({ ...now, isPinned, isPrTree }))
    }
    return
  }
  await update($, isStale, () => false)
  const found = await lookUp($, id)
  await update($, item, () =>
    found
      ? { ...found, isPinned, isPrTree, fetchedAt: clock }
      : isSame
        ? { ...now, isPinned, isPrTree, fetchedAt: 0 } // ADO didn't answer: keep what we had, try again next time
        : { id, title: '', url: '', parent: null, prs: [], isPinned, isPrTree, fetchedAt: 0 },
  )
}

// set the checkout's PR, looked up as seldom as the item
async function showPr($: EngineInterface, id: number | null, isPrTree: boolean, isForced: boolean) {
  const now = await read($, prHere)
  if (id === null) {
    await update($, prHere, () => null)
    return
  }
  const clock = await $.clock.now()
  const isSame = now?.id === id
  if (isSame && !isForced && now.isPrTree === isPrTree && clock - now.fetchedAt < STALE) {
    return
  }
  let found: LinkedPr | null = null
  try {
    found = JSON.parse(await run($, ['wr', 'title', String(id), '--json'])) as LinkedPr
  } catch {
    // ADO didn't answer: keep what we had, try again next time
  }
  await update($, prHere, () =>
    found
      ? { ...found, isPrTree, fetchedAt: clock }
      : isSame
        ? { ...now, isPrTree, fetchedAt: 0 }
        : { id, title: '', url: '', status: '', repo: '', isPrTree, fetchedAt: 0 },
  )
}

async function refresh($: EngineInterface, isForced = false) {
  const now = await read($, item)
  const at = await fromCheckout($)
  await update($, here, () => at.id)
  await showPr($, at.pr, at.isPrTree, isForced || (await read($, isStale)))
  if (at.pr !== null && !now?.isPinned) {
    await update($, isStale, () => false) // no item to look up, which else clears it
  }
  await show($, now?.isPinned ? now.id : at.id, now?.isPinned ?? false, at.isPrTree, isForced)
}

async function open($: EngineInterface, url: string) {
  if (url) {
    await run($, ['open', url])
  }
}

function brief(now: Item) {
  const lines = [
    `Denne økta jobber på work item #${now.id}: ${now.title || '(ukjent tittel)'}${now.url ? ` — ${now.url}` : ''}.`,
  ]
  if (now.parent) {
    lines.push(`Det ligger under #${now.parent.id}: ${now.parent.title} — ${now.parent.url}.`)
  }
  for (const pr of now.prs) {
    lines.push(`Lenket PR !${pr.id} (${pr.status}, ${pr.repo}): ${pr.title} — ${pr.url}.`)
  }
  lines.push('`wi show <id>` gir hele itemet.')

  return lines.join('\n')
}

function briefPr(pr: PrHere) {
  return `Denne økta jobber på PR !${pr.id}${pr.repo ? ` i ${pr.repo}` : ''}: ${pr.title || '(ukjent tittel)'}${pr.url ? ` — ${pr.url}` : ''}. Tallet er PR-ens, ikke et work item.`
}

// text in the band while fn runs, gone when it's over, also when it fails
async function during<T>($: EngineInterface, text: string, fn: () => Promise<T>) {
  await update($, loading, () => text)
  try {
    return await fn()
  } finally {
    await update($, loading, () => '')
  }
}

async function pick($: EngineInterface, value: string) {
  await update($, choices, () => null)
  const at = await fromCheckout($)
  if (value === CHECKOUT) {
    await during($, at.id === null ? '' : `henter #${at.id} …`, () => show($, at.id, false, at.isPrTree))
  } else {
    await during($, `henter #${value} …`, () => show($, Number(value), true, at.isPrTree))
  }
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    await $.command.register({ name: 'wi', description: 'Work itemet økta jobber på; /wi velger blant mine, /wi <id> tar det' })
    await update($, loading, () => '') // a reload cut off what was under way
    await refresh($, true)

    return next(e)
  })

  // the session may cd into a worktree, switch branch or open a PR during a turn
  on('turn.complete', async ($, e, next) => {
    await refresh($)

    return next(e)
  })

  on('tool.call', { tool: 'Bash' }, async ($, e, next) => {
    const ran = await next(e)
    if (CHANGES.test(e.command)) {
      await update($, isStale, () => true)
    }

    return ran
  })

  on('command.run', { command: 'wi' }, async ($, e) => {
    const given = e.args.trim().replace(/^#/, '')
    if (/^\d+$/.test(given)) {
      const at = await fromCheckout($)
      await during($, `henter #${given} …`, () => show($, Number(given), true, at.isPrTree))
      const now = await read($, item)

      return { text: now ? `#${now.id} ${now.title}` : `#${given}` }
    }
    if (given !== '') {
      return { text: 'Bruk: /wi velger blant mine åpne, /wi <id> tar det.' }
    }
    const at = await fromCheckout($)
    await update($, here, () => at.id)
    let mine: Choice[] = []
    try {
      mine = JSON.parse(await during($, 'henter dine work items …', () => run($, ['wi', 'mine', '--json']))) as Choice[]
    } catch {
      // ADO didn't answer: the picker still offers the checkout's
    }
    await update($, choices, () => mine)

    return { text: 'Velg over prompten.' }
  })

  // the item beside the prompt, the first time and whenever it changed
  on('prompt.submit', async ($, e, next) => {
    await update($, choices, () => null) // typing on past the picker closes it
    const now = await read($, item)
    const pr = await read($, prHere)
    const text = now ? brief(now) : pr ? briefPr(pr) : ''
    if (!text || text === (await read($, told))) {
      return next(e)
    }
    await update($, told, () => text)

    return next({ ...e, context: [...(e.context ?? []), text] })
  })

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    if (e.props.hasSurvey) {
      return next(e)
    }
    const { Box, Button, Select, Text } = $.ui.resolve(e)
    const fetching = await read($, loading)
    if (fetching) {
      return <Text color="yellow">⏳ {fetching}</Text>
    }
    const list = await read($, choices)
    if (list !== null) {
      const id = await read($, here)
      const options = [
        { value: CHECKOUT, label: id === null ? 'ingen (checkouten har ingen id)' : `checkoutens: #${id}` },
        ...list.map(c => ({ value: String(c.id), label: `#${c.id} ${c.type} · ${c.state} — ${c.title}` })),
      ]

      return (
        <Box flexDirection="column">
          <Box gap={1}>
            <Text>🎫 Hvilket work item jobber økta på?</Text>
            <Button key="cancel" onPress={() => update($, choices, () => null)}>
              <Text dimColor>avbryt</Text>
            </Button>
          </Box>
          <Select key="pick" options={options} autoFocus onSelect={value => pick($, value)} />
        </Box>
      )
    }
    const now = await read($, item)
    if (now === null) {
      const own = await read($, prHere)
      if (own === null) {
        return next(e)
      }

      return (
        <Box gap={1}>
          <Box flexShrink={1} flexGrow={1}>
            <Text wrap="truncate-end">
              🔀 <Text color="cyan">!{own.id}</Text> {own.title || <Text dimColor>(fant ikke tittelen)</Text>}
              {own.repo ? <Text dimColor>  {own.repo}</Text> : null}
            </Text>
          </Box>
          {own.url ? (
            <Box flexShrink={0}>
              {/* in fleet's worktrees o is pr-utkast's */}
              <Button key="open" hotkey={own.isPrTree ? undefined : 'o'} onPress={() => open($, own.url)}>
                <Text dimColor>åpne</Text>
              </Button>
            </Box>
          ) : null}
        </Box>
      )
    }
    const pr = now.prs[0]

    // one row: the titles shrink and end in …, the short buttons keep their width
    return (
      <Box gap={1}>
        <Box flexShrink={1} flexGrow={1}>
          <Text wrap="truncate-end">
            🎫 <Text color="cyan">#{now.id}</Text> {now.title || <Text dimColor>(fant ikke tittelen)</Text>}
            {now.parent ? <Text dimColor>  ← #{now.parent.id} {now.parent.title}</Text> : null}
          </Text>
        </Box>
        <Box flexShrink={0} gap={1}>
          {pr ? (
            <Button key="pr" hotkey={now.isPrTree ? undefined : 'p'} onPress={() => open($, pr.url)}>
              <Text color={pr.status === 'active' ? 'green' : undefined} dimColor={pr.status !== 'active'}>
                !{pr.id}{pr.status === 'completed' ? ' ✓' : ''}{now.prs.length > 1 ? ` +${now.prs.length - 1}` : ''}
              </Text>
            </Button>
          ) : null}
          {now.parent ? (
            <Button key="parent" hotkey="u" onPress={() => open($, now.parent?.url ?? '')}>
              <Text dimColor>↑#{now.parent.id}</Text>
            </Button>
          ) : null}
          <Button key="open" hotkey="o" onPress={() => open($, now.url)}>
            <Text dimColor>åpne</Text>
          </Button>
        </Box>
      </Box>
    )
  })
}
