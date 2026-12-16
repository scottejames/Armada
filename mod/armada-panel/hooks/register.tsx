import { atom, read, update } from 'claude-code'
import type { Register } from 'claude-code'

import type { AgentLine, Fleet } from '../types'

// Armada beside the chat. Every 2 seconds while the pane is open it asks `armada sessions --json` (the same
// logic as the board, so the two always agree) and draws one line per running agent.
const PANE = 'armada'
const EVERY_MS = 2000
const fleet = atom({ plugin: 'armada-panel', key: 'fleet' } as const, { lines: [], problem: '' }, {
  shape: 'fleet-1', // change when AgentLine's fields change: declines what an earlier version stored
})
const STATUS_COLOR: Record<string, string> = { working: 'success', waiting: 'warning', quiet: 'inactive' }

export const register: Register = on => {
  let timer: { cancel: () => void } | undefined

  on('session.start', async ($, e, next) => {
    await $.command.register({ name: 'armada', description: 'Show Armada beside the chat: every running agent' })
    return next(e)
  })

  on('command.run', { command: 'armada' }, async $ => {
    await $.ui.open({ id: PANE, title: 'Armada' })
    const refresh = async () => {
      let got: Fleet
      try {
        const out = await $.process.run(['armada', 'sessions', '--json'])
        got = parseFleet(out.exitCode, out.stdout)
      } catch {
        got = { lines: [], problem: CANT_RUN }
      }
      await update($, fleet, () => got)
    }
    timer?.cancel()
    timer = $.clock.every(EVERY_MS, () => void refresh())
    await refresh()
    return { text: 'Armada opened beside the chat.' }
  })

  on('ui.close', { id: PANE }, async ($, e, next) => {
    timer?.cancel() // nothing runs while the pane is closed
    timer = undefined
    return next(e)
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Text } = $.ui.resolve(e)
    const { lines, problem } = await read($, fleet)
    const room = Math.max(1, (e.viewport?.rows ?? 24) - 2)
    if (problem) return <Text color="error">{problem}</Text>
    if (lines.length === 0) return <Text dimColor>No agents running.</Text>
    return (
      <Box flexDirection="column">
        {lines.slice(0, room).map(line => {
          const [who, state, rest] = lineText(line)
          return (
            <Text wrap="truncate-end">
              <Text bold={!line.subagent}>{who}</Text> <Text color={STATUS_COLOR[line.status]}>{state}</Text>{' '}
              <Text dimColor>{rest}</Text>
            </Text>
          )
        })}
      </Box>
    )
  })
}

const CANT_RUN = "Can't run armada: install it with uv tool install (see Armada's README)."

/** `armada sessions --json`'s answer as the panel's lines, or the problem to show instead. */
export function parseFleet(exitCode: number, stdout: string): Fleet {
  if (exitCode !== 0) return { lines: [], problem: 'armada sessions failed: is Armada up to date?' }
  try {
    const lines = JSON.parse(stdout)
    return Array.isArray(lines) ? { lines, problem: '' } : { lines: [], problem: 'armada sent something unexpected.' }
  } catch {
    return { lines: [], problem: 'armada sent something unexpected.' }
  }
}

/** One agent: who, status and time, context, then what it's doing, cut to the pane's width. */
export function lineText(line: AgentLine): [string, string, string] {
  const who = line.subagent ? `  ↳ ${line.agent}` : `${line.session} ${line.agent}`
  return [who, `${line.status} ${line.for}`, [line.ctx, line.activity].filter(Boolean).join('  ')]
}
