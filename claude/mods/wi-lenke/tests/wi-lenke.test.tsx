import { expect, test } from 'claude-code/testing'
import type { TestBody } from 'claude-code/testing'

const BAND = { plugin: 'wi-lenke', component: 'AbovePrompt', props: {
    hasSurvey: false, isCollapsed: false, isWorking: false, maxRows: 10, bodyColumns: 100,
    scroll: { offset: 0, bodyRows: 10 }, view: {},
  },
} as const

const WI = { command: 'wi', origin: { kind: 'composer' }, presentation: { isFullscreen: false, columns: 100 } } as const

// a checkout: its top folder and branch; `wi title` answers for 9006 and 1234
function checkout(on: Parameters<TestBody>[1], top: string, branch: string, opened: string[] = []) {
  on('command.register', () => ({ value: { command: 'wi' } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.cwd', () => ({ value: top }))
  on('process.run', (_, e) => {
    const [cmd, sub, arg] = e.argv
    const out = (stdout: string, exitCode = 0) => ({ value: { exitCode, stdout, stderr: '', isStdoutTruncated: false, isStderrTruncated: false } })
    if (cmd === 'git' && sub === 'rev-parse') return out(top)
    if (cmd === 'git' && sub === 'branch') return out(branch)
    if (cmd === 'wi' && sub === 'title') return out({ '9006': 'Adressesøk', '1234': 'Annen sak' }[arg ?? ''] ?? '', 0)
    if (cmd === 'wi' && sub === 'open') { opened.push(arg ?? ''); return out('') }
    return out('', 1)
  })
}

test('the worktree folder names the item; o opens it', async ($, on) => {
  const opened: string[] = []
  checkout(on, '/r/core/.claude/worktrees/fleet-9006', 'worktree-fleet-9006', opened)
  await $.session.start({ cwd: '/r/core/.claude/worktrees/fleet-9006', surface: 'terminal', isInteractive: true })
  for (const surface of ['terminal', 'desktop'] as const) {
    const ui = await $.ui.mount({ ...BAND, surface })
    expect((await ui.find({ type: 'Text', text: /9006/ }))?.text).toContain('#9006 Adressesøk')
    await ui.press({ key: 'open' })
    await ui.unmount()
  }
  expect(opened).toEqual(['9006', '9006'])
})

test('the branch names it when the folder does not', async ($, on) => {
  checkout(on, '/r/core', 'feat/9006-adresse')
  await $.session.start({ cwd: '/r/core', surface: 'terminal', isInteractive: true })
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect((await ui.find({ type: 'Text', text: /9006/ }))?.text).toContain('Adressesøk')
  await ui.unmount()
})

test('nothing on master or in a PR worktree; /wi <id> picks one, /wi goes back', async ($, on) => {
  checkout(on, '/r/core/.claude/worktrees/fleet-pr-7012-review', 'feat/9006-x')
  await $.session.start({ cwd: '/r/core', surface: 'terminal', isInteractive: true })
  let ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /🎫/ })).toBeUndefined()
  await ui.unmount()

  expect((await $.command.run({ ...WI, args: '#1234' })).text).toBe('#1234 Annen sak')
  ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect((await ui.find({ type: 'Text', text: /1234/ }))?.text).toContain('Annen sak')
  await ui.unmount()

  expect((await $.command.run({ ...WI, args: '' })).text).toContain('Ingen work item')
})
