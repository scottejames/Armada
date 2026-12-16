/** One running agent, as `armada sessions --json` gives it: each cell already written as the board writes it. */
export type AgentLine = {
  session: string
  agent: string
  subagent: boolean
  status: string
  for: string
  ctx: string
  activity: string
}

/** What the panel shows: the latest lines, or why there are none. */
export type Fleet = { lines: AgentLine[]; problem: string }

declare module 'claude-code' {
  interface PluginState {
    'armada-panel': { fleet: Shaped<Fleet> }
  }
}
