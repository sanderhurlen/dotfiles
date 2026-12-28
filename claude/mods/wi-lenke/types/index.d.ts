export type Link = { id: number; title: string; url: string }
export type LinkedPr = Link & { status: string; repo: string }
export type Item = Link & {
  isPinned: boolean
  isPrTree: boolean // the checkout is a PR's worktree: pr-utkast's keys are there, so p stays free
  parent: Link | null
  prs: LinkedPr[]
  fetchedAt: number // ms; 0 when ADO didn't answer
}
export type PrHere = LinkedPr & {
  isPrTree: boolean // fleet's worktree: pr-utkast's keys are there, so o stays free
  fetchedAt: number // ms; 0 when ADO didn't answer
}
export type Choice = { id: number; title: string; type: string; state: string }

declare module 'claude-code' {
  interface PluginState {
    'wi-lenke': {
      item: Shaped<Item | null>
      pr: Shaped<PrHere | null> // the PR whose worktree this is; shown when no item is picked by hand
      isStale: boolean // a command in the session may have changed the item or its PRs
      loading: string // what I asked for and is being fetched, '' when nothing is
      told: string // the brief the model last got beside a prompt
      choices: Shaped<Choice[] | null> // /wi's picker: my open items, null when it's closed
      here: number | null // the checkout's own id, the picker's first option
    }
  }
}
