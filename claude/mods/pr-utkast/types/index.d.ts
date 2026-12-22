export type DraftComment = { where: string; text: string; isSkipped: boolean }
// an existing thread the draft answers and/or sets fixed; text is '' when it only does the latter
export type DraftThread = { id: number; text: string; isSkipped: boolean; isResolved: boolean }
// what was said in it, from Azure
export type Asked = { id: number; where: string; comments: { who: string; text: string }[] }
export type Draft = {
  id: number
  repo: string
  line: string
  isPosted: boolean
  vote: string
  comments: DraftComment[]
  threads: DraftThread[]
  summary: string
  questions: string[]
}
export type Pr = { id: number; repo: string }

declare module 'claude-code' {
  interface PluginState {
    'pr-utkast': {
      prs: Shaped<Pr[]>
      bound: { cwd: string; ids: number[] }
      drafts: Shaped<Draft[]>
      confirming: number | 'all' | null
      gone: number[]
      closing: string // what fleet says it's doing to this session right now, '' when nothing
      doing: Record<string, string> // what is under way per PR id («poster …»); its buttons wait
      paneFor: number | null
      asked: { pr: number; threads: Asked[] } | null
    }
  }
}
