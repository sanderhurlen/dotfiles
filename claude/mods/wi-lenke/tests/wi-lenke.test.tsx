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
const WI = { command: 'wi', origin: { kind: 'composer' }, presentation: { isFullscreen: false, columns: 100 } } as const

const U = (id: number) => `https://ado/_workitems/edit/${id}`
const ITEMS: Record<string, object> = {
  '9006': {
    id: 9006, title: 'Adressesøk', url: U(9006),
    parent: { id: 9000, title: 'Utland', url: U(9000) },
    prs: [{ id: 7012, title: 'feat: adresse', status: 'active', repo: 'core', url: 'https://ado/pr/7012' }],
  },
  '1234': { id: 1234, title: 'Annen sak', url: U(1234), parent: null, prs: [] },
}

// a checkout: its top folder and branch; `wi title --json` answers for ITEMS; `open` is recorded
function checkout(on: Parameters<TestBody>[1], top: string, branch: string, opened: string[] = []) {
  on('command.register', () => ({ value: { command: 'wi' } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.cwd', () => ({ value: top }))
  on('prompt.compose', () => ({ sections: [{ id: 'intro', text: 'intro', scope: 'shared' as const }] }))
  on('process.run', (_, e) => {
    const [cmd, sub, arg] = e.argv
    const out = (stdout: string, exitCode = 0) => ({ value: { exitCode, stdout, stderr: '', isStdoutTruncated: false, isStderrTruncated: false } })
    if (cmd === 'git' && sub === 'rev-parse') return out(top)
    if (cmd === 'git' && sub === 'branch') return out(branch)
    if (cmd === 'wi' && sub === 'title') return ITEMS[arg ?? ''] ? out(JSON.stringify(ITEMS[arg ?? ''])) : out('', 1)
    if (cmd === 'open') { opened.push(sub ?? ''); return out('') }
    return out('', 1)
  })
}

test('the worktree folder names the item; o, u and p open it, its parent and its PR', async ($, on) => {
  const opened: string[] = []
  checkout(on, '/r/core/.claude/worktrees/fleet-9006', 'worktree-fleet-9006', opened)
  await $.session.start({ cwd: '/r/core/.claude/worktrees/fleet-9006', surface: 'terminal', isInteractive: true })
  for (const surface of ['terminal', 'desktop'] as const) {
    const ui = await $.ui.mount({ ...BAND, surface })
    expect((await ui.find({ type: 'Text', text: /9006/ }))?.text).toContain('#9006 Adressesøk')
    expect((await ui.find({ type: 'Text', text: /9000/ }))?.text).toContain('Utland')
    expect((await ui.find({ type: 'Text', text: /7012/ }))?.text).toContain('!7012')
    await ui.press({ key: 'open' })
    await ui.press({ key: 'parent' })
    await ui.press({ key: 'pr' })
    await ui.unmount()
  }
  expect(opened).toEqual([U(9006), U(9000), 'https://ado/pr/7012', U(9006), U(9000), 'https://ado/pr/7012'])
})

test('the model is told which item, its parent and PR', async ($, on) => {
  checkout(on, '/r/core', 'feat/9006-adresse')
  await $.session.start({ cwd: '/r/core', surface: 'terminal', isInteractive: true })
  const { sections } = await $.prompt.compose({ model: 'm', promptModel: 'm', surfaces: [], tools: [], outputStyle: null, traits: [] })
  const mine = sections.find(s => s.id === 'wi-lenke:item')
  expect(mine?.scope).toBe('session')
  expect(mine?.text).toContain('#9006: Adressesøk')
  expect(mine?.text).toContain('#9000: Utland')
  expect(mine?.text).toContain('!7012')
})

test('nothing on master or in a PR worktree; /wi <id> picks one, /wi goes back', async ($, on) => {
  checkout(on, '/r/core/.claude/worktrees/fleet-pr-7012-review', 'feat/9006-x')
  await $.session.start({ cwd: '/r/core', surface: 'terminal', isInteractive: true })
  let ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /🎫/ })).toBeUndefined()
  await ui.unmount()
  const { sections } = await $.prompt.compose({ model: 'm', promptModel: 'm', surfaces: [], tools: [], outputStyle: null, traits: [] })
  expect(sections.map(s => s.id)).toEqual(['intro'])

  expect((await $.command.run({ ...WI, args: '#1234' })).text).toBe('#1234 Annen sak')
  ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect((await ui.find({ type: 'Text', text: /1234/ }))?.text).toContain('Annen sak')
  await ui.unmount()

  expect((await $.command.run({ ...WI, args: '' })).text).toContain('Ingen work item')
})
