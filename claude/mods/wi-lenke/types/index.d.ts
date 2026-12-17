export type Link = { id: number; title: string; url: string }
export type LinkedPr = Link & { status: string; repo: string }
export type Item = Link & {
  isPinned: boolean
  isPrTree: boolean // the checkout is a PR's worktree: pr-utkast's keys are there, so p stays free
  parent: Link | null
  prs: LinkedPr[]
}

declare module 'claude-code' {
  interface PluginState {
    'wi-lenke': {
      item: Shaped<Item | null>
    }
  }
}
