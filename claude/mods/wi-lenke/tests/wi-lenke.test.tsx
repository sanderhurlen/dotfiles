import { expect, test } from 'claude-code/testing'
import type { TestBody } from 'claude-code/testing'

const BAND = {
  plugin: 'wi-lenke',
  component: 'AbovePrompt',
  props: {
    hasSurvey: false, isCollapsed: false, isWorking: false, maxRows: 10, bodyColumns: 100,
    scroll: { offset: 0, bodyRows: 10 }, view: {},
  },
} as const
const SUBMIT = { wait: false, origin: { kind: 'composer' } } as const
const WI = { command: 'wi', origin: { kind: 'composer' }, presentation: { isFullscreen: false, columns: 100 } } as const
const TURN = { answer: 'ok', durationMs: 1, isAborted: false, turnId: 't', reason: 'answer' } as const

const U = (id: number) => `https://ado/_workitems/edit/${id}`
const ITEMS: Record<string, object> = {
  '9006': {
    id: 9006, title: 'Adressesøk', url: U(9006),
    parent: { id: 9000, title: 'Utland', url: U(9000) },
    prs: [{ id: 7012, title: 'feat: adresse', status: 'active', repo: 'core', url: 'https://ado/pr/7012' }],
  },
  '1234': { id: 1234, title: 'Annen sak', url: U(1234), parent: null, prs: [] },
}
const MINE = [{ id: 1234, title: 'Annen sak', type: 'Task', state: 'Doing' }]

type World = { opened: string[]; lookups: string[]; clock: number; held?: Promise<void> }

// a checkout: its top folder and branch; `wi title --json` answers for ITEMS, `wi mine --json` MINE
function checkout(on: Parameters<TestBody>[1], top: string, branch: string): World {
  const w: World = { opened: [], lookups: [], clock: 1_000_000 }
  on('command.register', () => ({ value: { command: 'wi' } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.cwd', () => ({ value: top }))
  on('clock.now', () => ({ value: w.clock }))
  on('turn.complete', () => ({ text: 'ok' }))
  on('prompt.submit', (_, e) => ({ text: e.text, context: (e as { context?: string[] }).context }))
  on('tool.call', () => ({ result: {} }) as never)
  on('process.run', async (_, e) => {
    const [cmd, sub, arg] = e.argv
    const out = (stdout: string, exitCode = 0) => ({ value: { exitCode, stdout, stderr: '', isStdoutTruncated: false, isStderrTruncated: false } })
    if (cmd === 'git' && sub === 'rev-parse') return out(top)
    if (cmd === 'git' && sub === 'branch') return out(branch)
    if (cmd === 'wi' && sub === 'title') {
      w.lookups.push(arg ?? '')
      await w.held
      return ITEMS[arg ?? ''] ? out(JSON.stringify(ITEMS[arg ?? ''])) : out('', 1)
    }
    if (cmd === 'wr' && sub === 'title') {
      w.lookups.push(`!${arg}`)
      return out(JSON.stringify({ id: Number(arg), title: 'feat: postgres', status: 'active', repo: 'innsikt', url: `https://ado/pr/${arg}` }))
    }
    if (cmd === 'wi' && sub === 'mine') return out(JSON.stringify(MINE))
    if (cmd === 'open') { w.opened.push(sub ?? ''); return out('') }
    return out('', 1)
  })
  return w
}

test('the worktree folder names the item; o, u and p open it, its parent and its PR', async ($, on) => {
  const w = checkout(on, '/r/core/.claude/worktrees/fleet-9006', 'worktree-fleet-9006')
  await $.session.start({ cwd: '/r/core/.claude/worktrees/fleet-9006', surface: 'terminal', isInteractive: true })
  for (const surface of ['terminal', 'desktop'] as const) {
    const ui = await $.ui.mount({ ...BAND, surface })
    expect((await ui.find({ type: 'Text', text: /9006/ }))?.text).toContain('#9006 Adressesøk')
    expect((await ui.find({ type: 'Text', text: /9006/ }))?.text).toContain('← #9000 Utland')
    await ui.press({ key: 'open' })
    await ui.press({ key: 'parent' })
    await ui.press({ key: 'pr' })
    await ui.unmount()
  }
  expect(w.opened).toEqual([U(9006), U(9000), 'https://ado/pr/7012', U(9006), U(9000), 'https://ado/pr/7012'])
})

test('ADO is asked again only after a command that may change it, or STALE', async ($, on) => {
  const w = checkout(on, '/r/core', 'feat/9006-adresse')
  await $.session.start({ cwd: '/r/core', surface: 'terminal', isInteractive: true })
  await $.turn.complete(TURN)
  await $.tool.call({ tool: 'Bash', command: 'ls' })
  await $.turn.complete(TURN)
  expect(w.lookups).toEqual(['9006'])
  await $.tool.call({ tool: 'Bash', command: 'git push -u origin HEAD' })
  await $.turn.complete(TURN)
  expect(w.lookups).toEqual(['9006', '9006'])
  w.clock += 6 * 60_000
  await $.turn.complete(TURN)
  expect(w.lookups).toEqual(['9006', '9006', '9006'])
})

for (const [top, branch] of [
  ['/r/x/.claude/worktrees/pr-8620-ready', 'tmp/pr-8620-ready'],
  ['/r/x/.claude/worktrees/fleet-pr-8620-fix', 'feat/9006-adresse'],
  ['/r/x/.claude/worktrees/pr8620-review', 'feat/9006-adresse'],
  ['/r/x', 'tmp/pr-8620-ready'],
] as const) {
  test(`a PR's checkout shows the PR, not the work item with its number: ${top} on ${branch}`, async ($, on) => {
    const w = checkout(on, top, branch)
    await $.session.start({ cwd: top, surface: 'terminal', isInteractive: true })
    const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
    expect((await ui.find({ type: 'Text', text: /8620/ }))?.text).toContain('!8620 feat: postgres')
    await ui.press({ key: 'open' })
    await ui.unmount()
    await $.turn.complete(TURN)
    expect(w.lookups).toEqual(['!8620'])
    expect(w.opened).toEqual(['https://ado/pr/8620'])
    expect((await $.prompt.submit({ ...SUBMIT, text: 'hei' })).context?.join('\n')).toContain('PR !8620 i innsikt: feat: postgres')
  })
}

test('a release branch is no item', async ($, on) => {
  checkout(on, '/r/core', 'release/2024.1')
  await $.session.start({ cwd: '/r/core', surface: 'terminal', isInteractive: true })
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /🎫/ })).toBeUndefined()
  await ui.unmount()
})

test('the model gets the item beside the first prompt, and again only when it changed', async ($, on) => {
  checkout(on, '/r/core', 'feat/9006-adresse')
  await $.session.start({ cwd: '/r/core', surface: 'terminal', isInteractive: true })
  const first = await $.prompt.submit({ ...SUBMIT, text: 'hei' })
  expect(first.context?.join('\n')).toContain('#9006: Adressesøk')
  expect(first.context?.join('\n')).toContain('#9000: Utland')
  expect(first.context?.join('\n')).toContain('!7012')
  expect((await $.prompt.submit({ ...SUBMIT, text: 'igjen' })).context ?? []).toEqual([])
  await $.command.run({ ...WI, args: '1234' })
  expect((await $.prompt.submit({ ...SUBMIT, text: 'nå' })).context?.join('\n')).toContain('#1234: Annen sak')
})

test('/wi opens a picker over my items and the checkout\'s; /wi <id> takes one', async ($, on) => {
  checkout(on, '/r/core/.claude/worktrees/fleet-pr-7012-review', 'feat/9006-x')
  await $.session.start({ cwd: '/r/core', surface: 'terminal', isInteractive: true })
  let ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /🎫/ })).toBeUndefined() // a PR's worktree: pr-utkast's
  await ui.unmount()

  expect((await $.command.run({ ...WI, args: '' })).text).toContain('Velg')
  ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  await ui.select({ key: 'pick', value: '1234' })
  await ui.unmount()
  ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect((await ui.find({ type: 'Text', text: /1234/ }))?.text).toContain('Annen sak')
  await ui.unmount()

  await $.command.run({ ...WI, args: '' })
  ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  await ui.select({ key: 'pick', value: 'checkout' })
  await ui.unmount()
  ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /🎫/ })).toBeUndefined()
  await ui.unmount()

  expect((await $.command.run({ ...WI, args: '#9006' })).text).toBe('#9006 Adressesøk')
})

test('while the item I asked for is fetched, the band says so', async ($, on) => {
  const w = checkout(on, '/r/core', 'main')
  await $.session.start({ cwd: '/r/core', surface: 'terminal', isInteractive: true })
  let finish = () => {}
  w.held = new Promise<void>(resolve => { finish = resolve })
  const asked = $.command.run({ ...WI, args: '9006' })
  while (!w.lookups.includes('9006')) await Promise.resolve()
  let ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect((await ui.find({ type: 'Text', text: /⏳/ }))?.text).toBe('⏳ henter #9006 …')
  await ui.unmount()
  finish()
  await asked
  ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /⏳/ })).toBeUndefined()
  expect((await ui.find({ type: 'Text', text: /9006/ }))?.text).toContain('Adressesøk')
  await ui.unmount()
})
