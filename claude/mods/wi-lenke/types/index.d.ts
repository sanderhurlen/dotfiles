export type Item = { id: number; title: string; isPinned: boolean }

declare module 'claude-code' {
  interface PluginState {
    'wi-lenke': {
      item: Item | null
    }
  }
}
