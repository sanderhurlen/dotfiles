// wi-lenke — the work item this session works on, above the prompt: 🎫 #<id> <title>, o opens it.
// The id comes from the checkout the way fleet reads it (worktree folder or branch: fleet-<id>,
// t<id>, feat/<id>-…, Claude's worktree-fleet-<id>); not in a PR's worktree (fleet-pr-<id>-…, that's
// pr-utkast's). `/wi <id>` picks one by hand, `/wi` goes back to the checkout's. The title is `wi title`'s.

import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { Item } from '../types'

const item = atom({ plugin: 'wi-lenke', key: 'item' } as const, null)

// as bin/fleet's TREE_ID
const TREE_ID = /(?:^t?|[-_/+])(\d{3,6})(?=$|[-_/+.])/
const PR_TREE = /fleet-(?:pr-\d+-[a-z][a-z-]*|review\d+|pr\d+)$/

async function run($: EngineInterface, argv: string[]) {
  const { exitCode, stdout } = await $.process.run(argv, { timeoutMs: 30_000 })

  return exitCode === 0 ? stdout.trim() : ''
}

// the id in the checkout's folder name, else its branch; none in a PR's worktree
async function fromCheckout($: EngineInterface): Promise<number | null> {
  const top = (await run($, ['git', 'rev-parse', '--show-toplevel'])) || (await $.session.cwd())
  const dir = top.split('/').pop() ?? ''
  if (PR_TREE.test(dir)) {
    return null
  }
  const branch = await run($, ['git', 'branch', '--show-current'])
  const found = TREE_ID.exec(dir) ?? TREE_ID.exec(branch)

  return found ? Number(found[1]) : null
}

async function show($: EngineInterface, id: number | null, isPinned: boolean) {
  const now = await read($, item)
  if (id === null) {
    await update($, item, () => null)
  } else if (now?.id !== id || now.isPinned !== isPinned || !now.title) {
    const title = now?.id === id && now.title ? now.title : await run($, ['wi', 'title', String(id)])
    await update($, item, () => ({ id, title, isPinned }))
  }
}

async function refresh($: EngineInterface) {
  const now = await read($, item)
  if (!now?.isPinned) {
    await show($, await fromCheckout($), false)
  }
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    await $.command.register({ name: 'wi', description: 'Work itemet økta jobber på; /wi <id> velger, /wi alene tar checkoutens' })
    await refresh($)

    return next(e)
  })

  // the session may cd into a worktree or switch branch during a turn
  on('turn.complete', async ($, e, next) => {
    await refresh($)

    return next(e)
  })

  on('command.run', { command: 'wi' }, async ($, e) => {
    const given = e.args.trim().replace(/^#/, '')
    if (/^\d+$/.test(given)) {
      await show($, Number(given), true)
    } else if (given === '') {
      await update($, item, () => null)
      await refresh($)
    } else {
      return { text: 'Bruk: /wi <id> velger, /wi alene tar checkoutens.' }
    }
    const now = await read($, item)

    return { text: now ? `#${now.id} ${now.title}` : 'Ingen work item i checkouten — /wi <id>.' }
  })

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    const now = await read($, item)
    if (e.props.hasSurvey || now === null) {
      return next(e)
    }
    const { Box, Button, Text } = $.ui.resolve(e)

    return (
      <Box gap={1}>
        <Text>
          🎫 <Text color="cyan">#{now.id}</Text> {now.title || <Text dimColor>(fant ikke tittelen)</Text>}
        </Text>
        <Button
          key="open"
          label="åpne"
          hotkey="o"
          onPress={async () => {
            await run($, ['wi', 'open', String(now.id)])
          }}
        />
      </Box>
    )
  })
}
