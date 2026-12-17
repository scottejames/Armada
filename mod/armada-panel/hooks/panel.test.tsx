import { expect, test } from 'claude-code/testing'

import { lineText, parseFleet } from './register'

const PANE = {
  plugin: 'armada-panel',
  component: 'Pane',
  requestId: 'armada',
  props: {
    title: 'Armada',
    isFocused: false,
    bodyColumns: 60,
    placement: 'dock',
    scroll: { offset: 0, bodyRows: 20 },
    view: {},
  },
} as const

const FLEET = [
  { session: 'Fami…→Armada', agent: 'main', subagent: false, status: 'working', for: '2m', ctx: '18%',
    activity: 'Bash git status' },
  { session: 'FamilyBrain', agent: 'household', subagent: true, status: 'working', for: '12s', ctx: '41k',
    activity: 'thinking…' },
]

test('the lines say who, their state, context and activity', () => {
  expect(lineText(FLEET[0])).toEqual(['Fami…→Armada main', 'working 2m', '18%  Bash git status'])
  expect(lineText(FLEET[1])).toEqual(['  ↳ household', 'working 12s', '41k  thinking…'])
})

const ANSWER = JSON.stringify({ agents: FLEET, usage: 'Session 23% · Week 41%' })

test("armada's answer, or what went wrong, becomes what the pane shows", () => {
  expect(parseFleet(0, ANSWER)).toEqual({ lines: FLEET, usage: 'Session 23% · Week 41%', problem: '' })
  expect(parseFleet(0, JSON.stringify({ agents: [] }))).toEqual({ lines: [], usage: '', problem: '' })
  expect(parseFleet(1, '').problem).toMatch(/failed/)
  expect(parseFleet(0, 'not json').problem).toMatch(/unexpected/)
  expect(parseFleet(0, '{}').problem).toMatch(/unexpected/)
  expect(parseFleet(0, JSON.stringify(FLEET)).problem).toMatch(/unexpected/) // the old list form: Armada out of date
})

test('/armada opens the pane and lists every running agent, on every surface', async ($, on) => {
  on('command.register', () => ({ value: { command: 'armada' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('process.run', () => ({ value: { exitCode: 0, stdout: ANSWER, stderr: '' } }))
  on('clock.every', () => ({ value: undefined }))

  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await $.command.run({ command: 'armada', args: '' })

  for (const surface of ['terminal', 'desktop', 'vscode', 'mobile'] as const) {
    const ui = await $.ui.mount({ ...PANE, surface })
    expect((await ui.find({ type: 'Text', text: /household/ }))?.text).toMatch(/↳ household working 12s/)
    expect((await ui.find({ type: 'Text', text: /Armada main/ }))?.text).toMatch(/18%  Bash git status/)
    expect((await ui.find({ type: 'Text', text: /Session/ }))?.text).toBe('Session 23% · Week 41%')
    await ui.unmount()
  }
})

test('with nothing running, the pane says so', async ($, on) => {
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  expect((await ui.find({ type: 'Text' }))?.text).toBe('No agents running.')
  await ui.unmount()
})
