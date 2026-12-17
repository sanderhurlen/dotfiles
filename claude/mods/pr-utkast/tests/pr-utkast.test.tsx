import { expect, test } from 'claude-code/testing'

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
    if (e.argv[1] === 'title') return { value: { exitCode: 0, stdout: `Tittel ${e.argv[2]}`, stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
    const out = flag === '--line' ? JSON.stringify(LINE(votes[id ?? ''] ?? '')) : ''
    return { value: { exitCode: 0, stdout: out, stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
  })
  await $.session.start({ cwd: '/g', surface: 'terminal', isInteractive: true })
  for (const surface of ['terminal', 'desktop'] as const) {
    const ui = await $.ui.mount({ ...BAND, surface })
    expect((await ui.find({ type: 'Text', text: /!8503 core/ }))?.text).toContain('!8503 core Tittel 8503')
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
