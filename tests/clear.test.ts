import { expect, mock, test } from 'claude-code/testing'

const LIMIT = { state: 'STATE.md', clearAt: 1000, cancelSeconds: 5 }

// A session whose hooks here stand for the engine. `settings: null` is a
// project without the plugin's settings file.
function world(on: any, { settings = LIMIT as unknown, tokens = 5000, saves = 'STATE.md' as string | null } = {}) {
  const clock = mock.clock(on)
  const w = {
    name: '', // the plugin's, from its manifest
    clock,
    tokens,
    version: 1,
    calls: [] as string[],
    prompts: [] as string[],
    toasts: [] as string[],
    startSays: '', // what the start hook of this plugin answers, after its name
    saving: '', // what the hook of PreToolUse has noted, as write.py does: the call that writes the state of this session, and that state
    saves, // the state that this session saves, by its role; null, none
    role: '', // the role that the start hook has noted
    tools: [] as string[], // the tools that it gives to Claude
    looked: [] as string[], // the files whose date it asked for
    others: false, // another session writes the state while this one makes its call
    due: undefined as unknown, // what the hook of Stop was told: null, or that a save is to be asked for
  }
  on('plugin.register', (_: any, e: any, next: any) => {
    w.name = e.name
    return next(e)
  })
  on('session.root', () => ({ value: '/project' }))
  on('session.usage', () => ({ value: { startedAt: 0, context: { tokens: w.tokens, window: 200000 }, rateLimits: [] } }))
  on('session.info', () => ({ value: { transcriptPath: '', state: { status: 'idle' } } }))
  on('session.id', () => ({ value: 'session-1' }))
  on('process.hookEnv', () => ({ value: { CLAUDE_PLUGIN_DATA: '/data' } }))
  on('fs.read', (_: any, e: any) => {
    const path = e.path.replaceAll('\\', '/')
    if (path.endsWith('/data/sessions/session-1/saving')) return w.saving ? { value: w.saving } : { deny: 'ENOENT' }
    if (path.endsWith('/data/sessions/session-1/role')) return w.role ? { value: w.role } : { deny: 'ENOENT' }
    if (settings === null || !path.endsWith(`/project/.claude/${w.name}.json`)) return { deny: 'ENOENT' }
    return { value: typeof settings === 'string' ? settings : JSON.stringify(settings) }
  })
  on('fs.stat', (_: any, e: any) => {
    w.looked.push(e.path)
    return { value: { kind: 'file', size: 10, mtimeMs: w.version, isLink: false } }
  })
  on('ui.toast', (_: any, e: any) => {
    w.toasts.push(e.text)
    return { value: undefined }
  })
  on('command.run', (_: any, e: any) => {
    w.calls.push(e.command)
    return { text: '' }
  })
  on('prompt.submit', (_: any, e: any) => {
    w.prompts.push(e.text)
    return { text: e.text }
  })
  on('tool.register', (_: any, e: any) => {
    w.tools.push(e.name)
    return { value: { tool: `mcp__${w.name}__${e.name}` } }
  })
  on('session.start', () => ({ cwd: '/project' }))
  on('turn.start', (_: any, e: any) => ({ turnId: e.turnId }))
  on('turn.complete', (_: any, e: any) => ({ text: e.answer }))
  on('classic.Stop', (_: any, e: any) => {
    w.due = e.save_due
    return {}
  })
  on('turn.step', async function* (_: any, e: any) {
    return { turnId: e.turnId, index: e.index, answer: 'done', toolUses: [], stopReason: 'end_turn', usage: null } as any
  })
  on('classic.SessionStart', () => ({ additionalContext: [`${w.name}: ${w.startSays}`] }))
  on('tool.call', (_: any, e: any) => {
    const target = e.file_path ?? e.command
    const written = e.tool !== 'Read' && /\/project\/(STATE\.md|states\/research\.md)$/.exec(target)?.[1]
    if (written || w.others) w.version += 1
    if (written && written === w.saves && !e.agentId) w.saving = `${e.tool_use_id} ${written}`
    return { result: {} }
  })
  return w
}

type Turn = { call?: object | null; running?: unknown[]; reason?: string; agentId?: string; id?: string; ask?: () => string; then?: () => unknown }

const write = (path: string) => ({ tool: 'Write', file_path: path, content: 'x' })

async function playTurn($: any, { call = write('/project/STATE.md'), running = [], reason = 'answer', agentId, id = 't1', ask, then }: Turn = {}) {
  await $.turn.start({ text: 'go', turnId: id })
  if (call) await $.tool.call({ ...call, ...(agentId && { agentId }) })
  await then?.()
  const answer = ask && (await $.tool.call({ tool: ask(), ...(agentId && { agentId }) }))
  await $.classic.Stop({ stop_hook_active: false, background_tasks: running })
  await $.turn.complete({ answer: 'done', durationMs: 1, isAborted: reason === 'aborted', turnId: id, reason })
  return answer
}

test('clears and goes on, once the margin is over', async ($, on) => {
  const w = world(on)
  await playTurn($)
  await w.clock.advance(4999)
  expect(w.calls).toEqual([])
  await w.clock.advance(1)
  expect(w.calls).toEqual(['clear'])
  expect(w.prompts).toHaveLength(1)
  expect(w.prompts[0]).toContain('STATE.md')
})

test('a shell command that writes the state counts as saving it', async ($, on) => {
  const w = world(on)
  await playTurn($, { call: { tool: 'Bash', command: 'echo done > /project/STATE.md' } })
  await w.clock.advance(5000)
  expect(w.calls).toEqual(['clear'])
})

test('uses 200,000 tokens and 10 seconds when the settings name neither', async ($, on) => {
  const w = world(on, { settings: { state: 'STATE.md' }, tokens: 199_999 })
  await playTurn($)
  await w.clock.advance(60_000)
  expect(w.calls).toEqual([])
  w.tokens = 200_000
  await playTurn($, { id: 't2' })
  await w.clock.advance(9_999)
  expect(w.calls).toEqual([])
  await w.clock.advance(1)
  expect(w.calls).toEqual(['clear'])
})

const ROLES = {
  ...LIMIT,
  lead: 'lead',
  roles: { lead: { writes: ['**'] }, research: { writes: ['notes/**'], state: 'states/research.md' } },
}

const REFUSALS: [string, Parameters<typeof world>[1], Turn][] = [
  ['the project has no settings file', { settings: null }, {}],
  ['the settings file is not JSON', { settings: '{ state' }, {}],
  ['the settings name no state file', { settings: { clearAt: 1000 } }, {}],
  ['the context is below the threshold', { tokens: 999 }, {}],
  ['the turn saved nothing', {}, { call: null }],
  ['the turn saved another file', {}, { call: write('/project/notes.txt') }],
  ['the turn saved a file of the same name elsewhere', {}, { call: write('/project/old/STATE.md') }],
  ['the turn only read the state', {}, { call: { tool: 'Read', file_path: '/project/STATE.md' } }],
  ['a subagent wrote the state', {}, { agentId: 'a1' }],
  ['a session without a role wrote the state', { settings: ROLES, saves: null }, {}],
  ['the session that directs wrote the state of another role', { settings: ROLES }, { call: write('/project/states/research.md') }],
  ['a command is running', {}, { running: [{ id: 'b1', type: 'shell', status: 'running', description: 'sleep' }] }],
  ['a subagent is running', {}, { running: [{ id: 'a1', type: 'subagent', status: 'running', description: 'look' }] }],
  ['the user interrupted the turn', {}, { reason: 'aborted' }],
  ['the turn ended in an error', {}, { reason: 'error' }],
]

for (const [why, setup, turn] of REFUSALS) {
  test(`does not clear when ${why}`, async ($, on) => {
    const w = world(on, setup)
    await playTurn($, turn)
    await w.clock.advance(60_000)
    expect(w.calls).toEqual([])
    expect(w.prompts).toEqual([])
  })
}

test('does not clear a session that only reads the state while another one writes it', async ($, on) => {
  const w = world(on)
  w.others = true
  await playTurn($, { call: { tool: 'Read', file_path: '/project/STATE.md' } })
  await w.clock.advance(60_000)
  expect(w.calls).toEqual([])
})

test('says that the settings file is not valid', async ($, on) => {
  const w = world(on, { settings: '{ state' })
  await playTurn($)
  expect(w.toasts[0]).toContain('not valid')
})

for (const state of ['../STATE.md', 'work/../../STATE.md', '/STATE.md', 'C:/STATE.md', '\\\\host\\share\\STATE.md']) {
  test(`does not look at a state outside the project: ${state}`, async ($, on) => {
    const w = world(on, { settings: { ...LIMIT, state }, saves: state })
    await playTurn($, { call: write(state) })
    await w.clock.advance(60_000)
    expect(w.looked).toEqual([])
    expect(w.calls).toEqual([])
    expect(w.toasts[0]).toContain('not valid')
  })
}

test('says it once in a session, not in every turn', async ($, on) => {
  const w = world(on, { settings: { clearAt: 1000 } })
  await playTurn($)
  await playTurn($, { id: 't2' })
  expect(w.toasts).toHaveLength(1)
})

test('is silent when the start hook has already said it', async ($, on) => {
  const w = world(on, { settings: '{ state' })
  w.startSays = 'its settings file is not valid, so it does nothing here: it is not JSON.'
  await $.classic.SessionStart({ source: 'startup' })
  await playTurn($)
  expect(w.toasts).toEqual([])
})

test('a role with a state file of its own is cleared and goes on from that file', async ($, on) => {
  const w = world(on, { settings: ROLES, saves: 'states/research.md' })
  await playTurn($, { call: write('/project/states/research.md') })
  await w.clock.advance(5000)
  expect(w.calls).toEqual(['clear'])
  expect(w.prompts[0]).toContain('Read states/research.md now')
})

test('a late note of a worker puts the clear off to the end of the turn that it begins', async ($, on) => {
  const w = world(on)
  await playTurn($)
  await w.clock.advance(3000)
  await $.prompt.submit({ text: 'Task 2 reported: done', wait: false, origin: { kind: 'peer' } } as any)
  await playTurn($, { call: null, id: 't2' })
  await w.clock.advance(4999)
  expect(w.calls).toEqual([])
  await w.clock.advance(1)
  expect(w.calls).toEqual(['clear'])
  expect(w.prompts[1]).toContain('Read STATE.md now')
})

test('a save counts no more once the user writes', async ($, on) => {
  const w = world(on)
  await playTurn($)
  expect(w.due).toBe(null)
  await $.prompt.submit({ text: 'wait', wait: false, origin: { kind: 'composer' } } as any)
  await playTurn($, { call: null, id: 't2' })
  expect(typeof w.due).toBe('string')
  await w.clock.advance(60_000)
  expect(w.calls).toEqual([])
})

test('what the user writes over a turn is in no save until the next request to the model', async ($, on) => {
  const w = world(on)
  const over = () => $.prompt.submit({ text: 'It is 8.', wait: false, turnId: 't1', origin: { kind: 'composer' } } as any)
  const step = async (index: number) => {
    for await (const _ of $.turn.step({ turnId: 't1', index, model: 'opus', messageCount: 1 } as any));
  }
  await playTurn($, { call: null, then: async () => {
    await step(0)
    await over()
    await $.tool.call(write('/project/STATE.md') as any)
  } })
  expect(typeof w.due).toBe('string')
  await w.clock.advance(60_000)
  expect(w.calls).toEqual([])
  await playTurn($, { call: null, then: async () => {
    await over()
    await step(1)
    await $.tool.call(write('/project/STATE.md') as any)
  } })
  expect(w.due).toBe(null)
  await w.clock.advance(5000)
  expect(w.calls).toEqual(['clear'])
})

test('the tool wants a save of its own turn, not of an earlier one', async ($, on) => {
  const w = world(on, { tokens: 300 })
  await playTurn($)
  const answer = await playTurn($, { call: null, id: 't2', ask: clearTool(w) })
  expect(answer.deny).toContain('Not cleared')
  await w.clock.advance(60_000)
  expect(w.calls).toEqual([])
})

test('does not clear after a save that is old by the end of the turn, and does after the next one', async ($, on) => {
  const w = world(on)
  await playTurn($, { then: () => (w.tokens += 101) }) // a tenth of clearAt is 100
  await w.clock.advance(60_000)
  expect(w.calls).toEqual([])
  await playTurn($, { id: 't2', then: () => (w.tokens += 100) })
  await w.clock.advance(5000)
  expect(w.calls).toEqual(['clear'])
})

test('a message during the margin cancels', async ($, on) => {
  const w = world(on)
  await playTurn($)
  await w.clock.advance(3000)
  await $.prompt.submit({ text: 'wait', wait: false, origin: { kind: 'composer' } } as any)
  await w.clock.advance(60_000)
  expect(w.calls).toEqual([])
  expect(w.prompts).toEqual(['wait'])
})

test('the band above the prompt says so, and its button cancels', async ($, on) => {
  const w = world(on)
  on('ui.render', ($: any, e: any) => {
    const { Text } = $.ui.resolve(e)
    return h(Text, {}, 'engine')
  })
  await playTurn($)
  const ui = await $.ui.mount({
    plugin: w.name,
    surface: 'desktop',
    component: 'AbovePrompt',
    props: { hasSurvey: false },
  } as any)
  expect((await ui.find({ type: 'Text' }))?.text).toContain('clearing in 5 s')
  await ui.press({ key: 'cancel' })
  expect((await ui.find({ type: 'Text' }))?.text).toBe('engine')
  await w.clock.advance(60_000)
  expect(w.calls).toEqual([])
  await ui.unmount()
})

test('does not clear again and again when clearAt is under what a cleared session holds', async ($, on) => {
  const w = world(on, { tokens: 5000 })
  await playTurn($)
  await w.clock.advance(5000)
  expect(w.calls).toEqual(['clear'])
  await playTurn($, { id: 't2' })
  await w.clock.advance(60_000)
  expect(w.calls).toEqual(['clear'])
  expect(w.toasts[0]).toContain('not cleared')
})

test('clears again when the context has grown back', async ($, on) => {
  const w = world(on)
  await playTurn($)
  await w.clock.advance(5000)
  w.tokens = 300
  await playTurn($, { call: null, id: 't2' })
  w.tokens = 5000
  await playTurn($, { id: 't3' })
  await w.clock.advance(5000)
  expect(w.calls).toEqual(['clear', 'clear'])
})

test('does not clear twice on one save, though it is not told that a session starts', async ($, on) => {
  const w = world(on)
  await playTurn($)
  await w.clock.advance(5000)
  w.tokens = 300
  await playTurn($, { call: null, id: 't2' })
  w.tokens = 5100
  await playTurn($, { call: null, id: 't3' })
  expect(typeof w.due).toBe('string')
  await w.clock.advance(60_000)
  expect(w.calls).toEqual(['clear'])
})

test('a role with a clearAt of its own is cleared at it, and the others at that of all', async ($, on) => {
  const { lead, research } = ROLES.roles
  const w = world(on, { settings: { ...ROLES, roles: { lead, research, long: { writes: ['**'], clearAt: 8000 } } } })
  w.role = 'long'
  await playTurn($)
  await w.clock.advance(60_000)
  expect(w.calls).toEqual([])
  w.tokens = 8000
  await playTurn($, { id: 't2' })
  await w.clock.advance(5000)
  expect(w.calls).toEqual(['clear'])
  w.tokens = 300
  await playTurn($, { call: null, id: 't3' })
  w.tokens = 5000
  w.role = 'lead'
  await playTurn($, { id: 't4' })
  await w.clock.advance(5000)
  expect(w.calls).toEqual(['clear', 'clear'])
})

test('says that the clearAt of a role is not valid', async ($, on) => {
  const w = world(on, { settings: { ...ROLES, roles: { lead: { writes: ['**'], clearAt: 'late' } } } })
  await playTurn($)
  await w.clock.advance(60_000)
  expect(w.calls).toEqual([])
  expect(w.toasts[0]).toContain('not valid')
})

// The tool with which the skill `migrate` clears a session of any length.
const clearTool = (w: { name: string }) => () => `mcp__${w.name}__clear`   // the name is known once the plugin is loaded

test('clears a short session that the user asked to clear, once', async ($, on) => {
  const w = world(on, { tokens: 300 })
  const answer = await playTurn($, { ask: clearTool(w) })
  expect(answer.result).toContain('5 seconds')
  await w.clock.advance(4999)
  expect(w.calls).toEqual([])
  await w.clock.advance(1)
  expect(w.calls).toEqual(['clear'])
  expect(w.prompts).toHaveLength(1)
  await playTurn($, { id: 't2' })
  await w.clock.advance(60_000)
  expect(w.calls).toEqual(['clear'])
})

test('a message cancels the clear that was asked for', async ($, on) => {
  const w = world(on, { tokens: 300 })
  await playTurn($, { ask: clearTool(w) })
  await $.prompt.submit({ text: 'wait', wait: false, origin: { kind: 'composer' } } as any)
  await w.clock.advance(60_000)
  expect(w.calls).toEqual([])
})

for (const [why, setup, turn] of [
  ['that did not save its state in the turn', {}, { call: null }],
  ['without a role, where there are roles', { settings: ROLES, saves: null }, {}],
  ['for a subagent', {}, { agentId: 'a1' }],
  ['in a project without the settings file', { settings: null }, {}],
] as [string, Parameters<typeof world>[1], Turn][]) {
  test(`does not clear a session ${why}, and says so to Claude`, async ($, on) => {
    const w = world(on, { tokens: 300, ...setup })
    const answer = await playTurn($, { ...turn, ask: clearTool(w) })
    expect(answer.deny).toContain('Not cleared')
    await w.clock.advance(60_000)
    expect(w.calls).toEqual([])
  })
}

test('tells the user when the clear that was asked for cannot be', async ($, on) => {
  const w = world(on, { tokens: 300 })
  await playTurn($, { ask: clearTool(w), running: [{ id: 'b1', type: 'shell', status: 'running', description: 'sleep' }] })
  await w.clock.advance(60_000)
  expect(w.calls).toEqual([])
  expect(w.toasts[0]).toContain('not cleared')
})

test('gives the tool once, from the start, and only in a project that is prepared', async ($, on) => {
  const w = world(on)
  await $.session.start({ cwd: '/project' } as any)
  expect(w.tools).toEqual(['clear'])
  await playTurn($)
  await playTurn($, { id: 't2' })
  expect(w.tools).toEqual(['clear'])
})

test('gives no tool in a project without the settings file', async ($, on) => {
  const w = world(on, { settings: null })
  await $.session.start({ cwd: '/project' } as any)
  await playTurn($)
  expect(w.tools).toEqual([])
})
