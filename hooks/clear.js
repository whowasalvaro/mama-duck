// Clears a long session at the end of a turn that saved the project's state,
// then starts it again from that state.
//
// A project opts in with .claude/<name of this plugin>.json:
//   { "state": "STATE.md", "clearAt": 200000, "cancelSeconds": 10 }
// `state` is the file that says where the work stands, from the project's root.
// The other two are optional. Without the file this module does nothing.

const CLEAR_AT = 200_000 // tokens in the context
const CANCEL_SECONDS = 10

let turn = null // the main loop's turn: its id, the project, what it saved
let pending = null // the clear that is waiting out its margin
let isJustCleared = false
let floor = 0 // tokens the session held right after this module cleared it

async function readProject($) {
  const root = await $.session.root()
  let text
  try {
    text = await $.fs.read(`${root}/.claude/${$.plugin.name}.json`)
  } catch {
    return null
  }
  let settings
  try {
    settings = JSON.parse(text)
  } catch {
    settings = null
  }
  const { state, clearAt = CLEAR_AT, cancelSeconds = CANCEL_SECONDS } = settings ?? {}
  if (typeof state !== 'string' || !state.trim() || !(clearAt > 0) || !(cancelSeconds >= 0)) {
    $.ui.toast(`${$.plugin.name}: its settings file is not valid, so nothing will be cleared.`)
    return null
  }
  const isAbsolute = /^([a-z]:)?[\\/]/i.test(state)
  return {
    state,
    path: isAbsolute ? state : `${root}/${state}`,
    fileName: state.split(/[\\/]/).pop(),
    clearAt,
    cancelSeconds,
  }
}

async function stamp($, path) {
  try {
    const { mtimeMs, size } = await $.fs.stat(path)
    return `${mtimeMs}:${size}`
  } catch {
    return 'missing'
  }
}

async function tokensHeld($) {
  return (await $.session.usage()).context.tokens ?? 0
}

async function measureFloor($) {
  if (!isJustCleared) return
  isJustCleared = false
  floor = await tokensHeld($)
}

function cancel($) {
  if (!pending) return
  pending.timer.cancel()
  pending = null
  $.ui.invalidate('ui.render')
}

// Decides, as a turn ends, whether the session is to be cleared.
async function considerClearing($, { project, isSaved, running }, reason) {
  await measureFloor($)
  // `running` stays null when the engine did not say what runs: no clear then.
  if (reason !== 'answer' || !isSaved || running?.length !== 0) return
  const tokens = await tokensHeld($)
  if (tokens < project.clearAt) return
  if (floor >= project.clearAt) {
    $.ui.toast(`${$.plugin.name}: not cleared. Once cleared it still held ${floor} tokens, over clearAt.`)
    return
  }
  const clear = { project, tokens }
  clear.timer = $.clock.after(project.cancelSeconds * 1000, () => {
    if (pending !== clear) return
    clearAndGoOn($, clear).catch(error =>
      $.ui.toast(`${$.plugin.name}: the session was not cleared. ${error.message}`),
    )
  })
  pending = clear
  $.ui.invalidate('ui.render')
}

async function clearAndGoOn($, { project, tokens }) {
  pending = null
  $.ui.invalidate('ui.render')
  const { state } = await $.session.info()
  if (state && state.status !== 'idle') return
  await $.command.run({ command: 'clear' })
  isJustCleared = true
  await $.prompt.submit({
    text:
      `This session was cleared automatically: its context had reached ${tokens} tokens. ` +
      `Read ${project.state} now and go on with the work that it says comes next. ` +
      'If it names no next work, say so and wait.',
  })
}

export function register(on) {
  on('turn.start', async ($, e, next) => {
    if (e.agentId === undefined) {
      cancel($)
      turn = { id: e.turnId, project: await readProject($), isSaved: false, running: null }
    }
    return next(e)
  })

  // Only a call of this session that names the state file and changes it counts
  // as saving: another session may write the same file while this one works.
  on('tool.call', async ($, e, next) => {
    const current = turn
    if (!current?.project || e.agentId !== undefined) return next(e)
    await measureFloor($)
    if (!JSON.stringify(e).includes(current.project.fileName)) return next(e)
    const before = await stamp($, current.project.path)
    const result = await next(e)
    if ((await stamp($, current.project.path)) !== before) current.isSaved = true
    return result
  })

  on('classic.Stop', ($, e, next) => {
    if (turn) turn.running = e.background_tasks ?? null
    return next(e)
  })

  on('turn.complete', async ($, e, next) => {
    const result = await next(e)
    if (e.agentId === undefined && e.turnId === turn?.id && turn.project) {
      await considerClearing($, turn, e.reason)
    }
    return result
  })

  on('prompt.submit', ($, e, next) => {
    cancel($)
    return next(e)
  })

  on('ui.render', { component: 'AbovePrompt' }, ($, e, next) => {
    if (!pending) return next(e)
    const { Box, Button, Text } = $.ui.resolve(e)
    const { project, tokens } = pending
    const text =
      `${tokens} tokens, state saved: clearing in ${project.cancelSeconds} s, ` +
      `then going on from ${project.state}. Any message cancels.`
    return h(
      Box,
      { gap: 'sm' },
      h(Text, {}, text),
      h(Button, { key: 'cancel', label: 'Cancel', onPress: () => cancel($) }),
    )
  })
}
