// wi-lenke — the work item this session works on, above the prompt:
//   🎫 #<id> <title> ← #<parent> <title>   !<pr> <title>
// o opens the item, u its parent, p its PR (the newest); the model reads the same in its system prompt.
// The id comes from the checkout the way fleet reads it (worktree folder or branch: fleet-<id>,
// t<id>, feat/<id>-…, Claude's worktree-fleet-<id>); not in a PR's worktree (fleet-pr-<id>-…, that's
// pr-utkast's). `/wi <id>` picks one by hand, `/wi` goes back to the checkout's.
// Everything about the item is `wi title <id> --json`'s.

import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { Item, Link, LinkedPr } from '../types'

// the tag declines the first version's item, which had no url, parent or PRs
const item = atom({ plugin: 'wi-lenke', key: 'item' } as const, null, { shape: 'item-2' })

// as bin/fleet's TREE_ID and PR_TREE
const TREE_ID = /(?:^t?|[-_/+])(\d{3,6})(?=$|[-_/+.])/
const PR_TREE = /fleet-(?:pr-\d+-[a-z][a-z-]*|review\d+|pr\d+)$/

type Found = Link & { parent: Link | null; prs: LinkedPr[] }

async function run($: EngineInterface, argv: string[]) {
  const { exitCode, stdout } = await $.process.run(argv, { timeoutMs: 30_000 })

  return exitCode === 0 ? stdout.trim() : ''
}

// the id in the checkout's folder name, else its branch; none in a PR's worktree
async function fromCheckout($: EngineInterface): Promise<{ id: number | null; isPrTree: boolean }> {
  const top = (await run($, ['git', 'rev-parse', '--show-toplevel'])) || (await $.session.cwd())
  const dir = top.split('/').pop() ?? ''
  if (PR_TREE.test(dir)) {
    return { id: null, isPrTree: true }
  }
  const branch = await run($, ['git', 'branch', '--show-current'])
  const found = TREE_ID.exec(dir) ?? TREE_ID.exec(branch)

  return { id: found ? Number(found[1]) : null, isPrTree: false }
}

async function lookUp($: EngineInterface, id: number): Promise<Found | null> {
  try {
    return JSON.parse(await run($, ['wi', 'title', String(id), '--json'])) as Found
  } catch {
    return null
  }
}

// set the item and look it up again: a PR may have come since
async function show($: EngineInterface, id: number | null, isPinned: boolean, isPrTree: boolean) {
  if (id === null) {
    await update($, item, () => null)
    return
  }
  const found = await lookUp($, id)
  const now = await read($, item)
  await update($, item, () =>
    found
      ? { ...found, isPinned, isPrTree }
      : now?.id === id
        ? { ...now, isPinned, isPrTree } // ADO didn't answer: keep what we had
        : { id, title: '', url: '', parent: null, prs: [], isPinned, isPrTree },
  )
}

async function refresh($: EngineInterface) {
  const now = await read($, item)
  const here = await fromCheckout($)
  if (now?.isPinned) {
    await show($, now.id, true, here.isPrTree)
  } else {
    await show($, here.id, false, here.isPrTree)
  }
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

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    await $.command.register({ name: 'wi', description: 'Work itemet økta jobber på; /wi <id> velger, /wi alene tar checkoutens' })
    await refresh($)

    return next(e)
  })

  // the session may cd into a worktree, switch branch or open a PR during a turn
  on('turn.complete', async ($, e, next) => {
    await refresh($)

    return next(e)
  })

  on('command.run', { command: 'wi' }, async ($, e) => {
    const given = e.args.trim().replace(/^#/, '')
    const here = await fromCheckout($)
    if (/^\d+$/.test(given)) {
      await show($, Number(given), true, here.isPrTree)
    } else if (given === '') {
      await show($, here.id, false, here.isPrTree)
    } else {
      return { text: 'Bruk: /wi <id> velger, /wi alene tar checkoutens.' }
    }
    const now = await read($, item)

    return { text: now ? `#${now.id} ${now.title}` : 'Ingen work item i checkouten — /wi <id>.' }
  })

  on('prompt.compose', async ($, e, next) => {
    const result = await next(e)
    const now = await read($, item)
    if (now === null) {
      return result
    }

    return { sections: [...result.sections, { id: 'wi-lenke:item', text: brief(now), scope: 'session' as const }] }
  })

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    const now = await read($, item)
    if (e.props.hasSurvey || now === null) {
      return next(e)
    }
    const { Box, Button, Text } = $.ui.resolve(e)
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
