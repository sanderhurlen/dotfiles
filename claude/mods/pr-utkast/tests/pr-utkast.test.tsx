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
  comments: [{ where: 'a.cs:1', text: 'x', skip: false }], threads: [], summary: '', questions: [],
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

test('a fix in the go worktree: found by session name, its answers under the threads they are to', async ($, on) => {
  const ran: string[][] = []
  on('command.register', () => ({ value: { command: 'x' } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.cwd', () => ({ value: '/r/visense-bff/.claude/worktrees/10150-trial' }))
  on('session.id', () => ({ value: 's1' }))
  on('fs.read', () => { throw new Error('no manifest') })
  on('ui.open', () => ({ value: { isPlaced: true } }) as never)
  on('process.run', (_, e) => {
    ran.push([...e.argv])
    const out = e.argv[0] === 'claude' ? [{ sessionId: 's0', name: 'fleet-pr-1-fix' }, { sessionId: 's1', name: 'fleet-pr-8600-fix' }]
      : e.argv[1] === 'threads' ? [{ id: 7, where: 'src/a.cs:33', status: 'aktiv', comments: [{ who: 'Kari', text: 'Blir 500' }] }]
        : { line: '1 svar · 1 lukkes', posted: false, vote: 'none', comments: [], summary: 'Fikset', questions: ['Sikker?'],
            threads: [{ thread: 7, text: 'Enig, fikset', skip: false, resolve: true }] }
    return { value: { exitCode: 0, stdout: JSON.stringify(out), stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
  })
  await $.session.start({ cwd: '/r', surface: 'terminal', isInteractive: true })
  const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect((await ui.find({ type: 'Text', text: /!8600/ }))?.text).toContain('!8600 visense-bff')
  expect(await ui.find({ type: 'Text', text: /💬1 svar/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /▸/ })).toBeUndefined()
  await ui.press({ key: 'comments-8600' })
  await ui.unmount()

  const pane = await $.ui.mount({ plugin: 'pr-utkast', component: 'Pane', requestId: 'pr-utkast', surface: 'terminal', props: {} } as never)
  for (const text of [/src\/a.cs:33/, /Kari: Blir 500/, /Enig, fikset/, /Sikker\?/]) {
    expect(await pane.find({ type: 'Text', text })).toBeDefined()
  }
  await pane.press({ key: 'reply-7' })
  await pane.press({ key: 'resolve-7' })
  await pane.unmount()
  expect(ran).toContainEqual(['wr', 'draft', '8600', '--skip-reply', '7'])
  expect(ran).toContainEqual(['wr', 'draft', '8600', '--resolve', '7'])
})

test('while it posts, the row says so and has no buttons; a second post is refused', async ($, on) => {
  let finish = () => {}
  const held = new Promise<void>(resolve => { finish = resolve })
  const ran: string[][] = []
  on('command.register', () => ({ value: { command: 'x' } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.cwd', () => ({ value: '/r/core/.claude/worktrees/fleet-pr-8503-review' }))
  on('fs.read', () => { throw new Error('no manifest') })
  on('ui.toast', () => ({ value: undefined }) as never)
  on('process.run', async (_, e) => {
    ran.push([...e.argv])
    if (e.argv[1] === 'post') await held
    const isPost = e.argv[1] === 'post'
    return { value: { exitCode: isPost ? 1 : 0, stdout: isPost ? '' : JSON.stringify(LINE('approve')), stderr: isPost ? 'ADO svarte ikke' : '', isStdoutTruncated: false, isStderrTruncated: false } }
  })
  await $.session.start({ cwd: '/r', surface: 'terminal', isInteractive: true })
  const POST = { command: 'post', args: '', origin: { kind: 'composer' }, presentation: { isFullscreen: false, columns: 100 } } as const
  const posting = $.command.run(POST)
  while (!ran.some(a => a[1] === 'post')) await Promise.resolve()

  let ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect((await ui.find({ type: 'Text', text: /⏳/ }))?.text).toBe('⏳ poster …')
  expect(await ui.find({ type: 'Button', key: 'post-8503' } as never)).toBeUndefined()
  await ui.unmount()
  expect((await $.command.run(POST)).text).toBe('!8503 postes allerede')

  finish()
  expect((await posting).text).toBe('ADO svarte ikke')
  expect(ran.filter(a => a[1] === 'post').length).toBe(1)
  ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /⏳/ })).toBeUndefined() // it failed: the buttons are back
  await ui.press({ key: 'post-8503' })
  await ui.unmount()
})

test('while fleet closes the session the band says so, also without a draft', async ($, on) => {
  const clock = mock.clock(on, { now: 1_000_000 })
  const NOTE = '/h/.cache/fleet/closing/s1'
  let note = ''
  on('command.register', () => ({ value: { command: 'x' } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.cwd', () => ({ value: '/r/core' }))
  on('session.id', () => ({ value: 's1' }))
  on('env.get', () => ({ value: '/h' }))
  on('fs.exists', (_, e) => ({ value: e.path === NOTE && note !== '' }))
  on('fs.read', (_, e) => {
    if (e.path !== NOTE) throw new Error('no manifest')
    return { value: note }
  })
  on('process.run', () => ({ value: { exitCode: 1, stdout: '', stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }))
  await $.session.start({ cwd: '/r', surface: 'terminal', isInteractive: true })
  const band = async () => {
    await clock.advance(1_000)
    const ui = await $.ui.mount({ ...BAND, surface: 'terminal' })
    const text = (await ui.find({ type: 'Text', text: /🧹/ }))?.text
    await ui.unmount()
    return text
  }
  expect(await band()).toBeUndefined()
  note = JSON.stringify({ at: 1_000_000, text: 'rydder …' })
  expect(await band()).toBe('🧹 rydder …')
  note = '' // it couldn't be closed after all
  expect(await band()).toBeUndefined()
  note = JSON.stringify({ at: 1_000_000 - 120_000, text: 'gammel' })
  expect(await band()).toBeUndefined()
})
