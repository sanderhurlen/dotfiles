import { expect, mock, test } from 'claude-code/testing'

const BAND = {
  plugin: 'pr-utkast',
  component: 'AbovePrompt',
  props: {
    hasSurvey: false, isCollapsed: false, isWorking: false, maxRows: 10, bodyColumns: 100,
    scroll: { offset: 0, bodyRows: 10 }, view: {},
  },
} as const
const LINE = (vote: string) => ({
  line: 'approve med forslag · 7 kommentarer', posted: false, vote,
  comments: [{ where: 'a.cs:1', text: 'x', skip: false }],
})

test('a group: one row per PR, the vote steps on', async ($, on) => {
  const votes: Record<string, string> = { '8503': 'suggestions', '8505': 'approve' }
  const ran: string[][] = []
  on('command.register', () => ({ value: { command: 'x' } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.cwd', () => ({ value: '/g' }))
  on('fs.read', () => ({ value: JSON.stringify({ prs: [{ id: 8503, repo: 'core' }, { id: 8505, repo: 'backoffice' }] }) }))
  on('process.run', (_, e) => {
    ran.push([...e.argv])
    const [, , id, flag, value] = e.argv
    if (flag === '--vote' && id && value) votes[id] = value
    const out = flag === '--line' ? JSON.stringify(LINE(votes[id ?? ''] ?? '')) : ''
    return { value: { exitCode: 0, stdout: out, stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
  })
  await $.session.start({ cwd: '/g', surface: 'terminal', isInteractive: true })
  for (const surface of ['terminal', 'desktop'] as const) {
    const ui = await $.ui.mount({ ...BAND, surface })
    expect((await ui.find({ type: 'Text', text: /!8503 core/ }))?.text).toContain('!8503 core')
    expect(await ui.find({ type: 'Text', text: /kommentarer/ })).toBeUndefined()
    expect(await ui.find({ type: 'Text', text: /skal løse/ })).toBeUndefined()
    expect((await ui.find({ type: 'Text', text: /forslag ▸/ }))?.text).toBe('forslag ▸')
    await ui.unmount()
  }
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  await ui.press({ key: 'vote-8503' })
  await ui.unmount()
  const ui2 = async (act: (u: typeof ui) => Promise<unknown>) => {
    const u = await $.ui.mount({ ...BAND, surface: 'terminal' })
    await act(u)
    await u.unmount()
  }
  await ui2(ui => ui.press({ key: 'open-8505' }))
  expect(ran).toContainEqual(['wr', 'draft', '8503', '--vote', 'wait'])
  expect(ran).toContainEqual(['wr', 'open', '8505'])

})

test('one PR in fleet\'s worktree: its repo is the clone\'s name', async ($, on) => {
  on('command.register', () => ({ value: { command: 'x' } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.cwd', () => ({ value: '/r/visense-core/.claude/worktrees/fleet-pr-8503-review' }))
  on('fs.read', () => { throw new Error('no manifest') })
  on('process.run', () => ({ value: { exitCode: 0, stdout: JSON.stringify(LINE('approve')), stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }))
  await $.session.start({ cwd: '/r', surface: 'terminal', isInteractive: true })
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect((await ui.find({ type: 'Text', text: /8503/ }))?.text).toContain('!8503 visense-core')
  await ui.unmount()
})

test('a PR left in state from elsewhere: a session outside fleet\'s worktrees shows no band', async ($, on) => {
  let cwd = '/r/visense-core/.claude/worktrees/fleet-pr-8503-review'
  on('command.register', () => ({ value: { command: 'x' } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.cwd', () => ({ value: cwd }))
  on('fs.read', () => { throw new Error('no manifest') })
  on('process.run', () => ({ value: { exitCode: 0, stdout: JSON.stringify(LINE('approve')), stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }))
  await $.session.start({ cwd, surface: 'terminal', isInteractive: true })
  cwd = '/Users/x/.dotfiles'
  await $.session.start({ cwd, surface: 'terminal', isInteractive: true })
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /8503/ })).toBeUndefined()
  await ui.unmount()
})

test('a group: Post alle asks once, posts each, and the ✓ rows go after a while', async ($, on) => {
  const posted = new Set<string>()
  const ran: string[][] = []
  const clock = mock.clock(on)
  on('command.register', () => ({ value: { command: 'x' } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.cwd', () => ({ value: '/g' }))
  on('fs.read', () => ({ value: JSON.stringify({ prs: [{ id: 8503, repo: 'core' }, { id: 8505, repo: 'backoffice' }] }) }))
  on('process.run', (_, e) => {
    ran.push([...e.argv])
    const [, cmd, id, flag] = e.argv
    if (cmd === 'post' && id) posted.add(id)
    const out = flag === '--line' ? JSON.stringify({ ...LINE('approve'), posted: posted.has(id ?? '') }) : 'ok'
    return { value: { exitCode: 0, stdout: out, stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
  })
  on('ui.toast', () => ({ value: undefined }) as never)
  await $.session.start({ cwd: '/g', surface: 'terminal', isInteractive: true })

  let ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  await ui.press({ key: 'post-all' })
  await ui.unmount()
  ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect((await ui.find({ type: 'Text', text: /\[y\/n\]/ }))?.text).toBe('[y/n] Post på !8503 core, !8505 backoffice?')
  await ui.press({ key: 'yes-all' })
  await ui.unmount()
  expect(ran.filter(a => a[1] === 'post')).toEqual([['wr', 'post', '8503'], ['wr', 'post', '8505']])

  ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect((await ui.find({ type: 'Text', text: /8503/ }))?.text).toBe('✓ !8503 core postet')
  expect(await ui.find({ type: 'Text', text: /\[y\/n\]/ })).toBeUndefined()
  await ui.unmount()

  await clock.advance(11_000)
  ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /8503/ })).toBeUndefined()
  await ui.unmount()
})
