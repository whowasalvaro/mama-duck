// Clears a long session at the end of a turn that saved the project's state,
// then starts it again from that state.
//
// A project opts in with .claude/<name of this plugin>.json; settings.schema.json
// says what it holds. This module uses `state`, the file that says where the work
// stands, and the `state` that a role may have of its own; `clearAt` and
// `cancelSeconds`. Without the file it does nothing.
//
// It also tells the hook of UserPromptSubmit, in `from_user`, whether the user
// wrote the message: only a module hears that, and a plugin has only one.

const CLEAR_AT = 200_000 // tokens in the context
const CANCEL_SECONDS = 10
const USERS = ['composer', 'bridge', 'slack-ping', 'sdk'] // the terminal, the phone, Slack, the desktop app or `claude -p`

let turn = null // the main loop's turn: its id, the project, the state it saved
let pending = null // the clear that is waiting out its margin
let isJustCleared = false
let isFaultTold = false // the user knows that the settings file is not valid
let floor = 0 // tokens the session held right after this module cleared it
let fromUser = false // the message that is entering: true, false or 'perhaps'
let isAfterLimit = false // the last turn ended at a usage limit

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
  const { state, roles, clearAt = CLEAR_AT, cancelSeconds = CANCEL_SECONDS } = settings ?? {}
  const files = [state, ...Object.values(roles ?? {}).map(role => role?.state ?? state)]
  const isValid = files.every(file => typeof file === 'string' && file.trim())
  if (!isValid || !(clearAt > 0) || !(cancelSeconds >= 0)) {
    if (!isFaultTold) $.ui.toast(`${$.plugin.name}: its settings file is not valid, so nothing will be cleared.`)
    isFaultTold = true
    return null
  }
  const states = [...new Set(files)].map(file => ({
    file,
    path: /^([a-z]:)?[\\/]/i.test(file) ? file : `${root}/${file}`,
    fileName: file.split(/[\\/]/).pop(),
  }))
  return { states, clearAt, cancelSeconds }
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
async function considerClearing($, { project, saved, running }, reason) {
  await measureFloor($)
  // `running` stays null when the engine did not say what runs: no clear then.
  if (reason !== 'answer' || !saved || running?.length !== 0) return
  const tokens = await tokensHeld($)
  if (tokens < project.clearAt) return
  if (floor >= project.clearAt) {
    $.ui.toast(`${$.plugin.name}: not cleared. Once cleared it still held ${floor} tokens, over clearAt.`)
    return
  }
  const clear = { saved, tokens, seconds: project.cancelSeconds }
  clear.timer = $.clock.after(clear.seconds * 1000, () => {
    if (pending !== clear) return
    clearAndGoOn($, clear).catch(error =>
      $.ui.toast(`${$.plugin.name}: the session was not cleared. ${error.message}`),
    )
  })
  pending = clear
  $.ui.invalidate('ui.render')
}

async function clearAndGoOn($, { saved, tokens }) {
  pending = null
  $.ui.invalidate('ui.render')
  const { state } = await $.session.info()
  if (state && state.status !== 'idle') return
  await $.command.run({ command: 'clear' })
  isJustCleared = true
  await $.prompt.submit({
    text:
      `This session was cleared automatically: its context had reached ${tokens} tokens. ` +
      `Read ${saved} now and go on with the work that it says comes next. ` +
      'If it names no next work, say so and wait.',
  })
}

export function register(on) {
  // When the settings are not valid the start hook says so: once is enough.
  on('classic.SessionStart', async ($, e, next) => {
    const result = await next(e)
    const told = result?.additionalContext ?? []
    if (told.some(text => text.startsWith(`${$.plugin.name}: its settings file is not valid`))) isFaultTold = true
    return result
  })

  on('turn.start', async ($, e, next) => {
    if (e.agentId === undefined) {
      cancel($)
      turn = { id: e.turnId, project: await readProject($), saved: null, running: null }
    }
    return next(e)
  })

  // Only a call of this session that names a state file and changes it counts as
  // saving: another session may write the same file while this one works.
  on('tool.call', async ($, e, next) => {
    const current = turn
    if (!current?.project || e.agentId !== undefined) return next(e)
    await measureFloor($)
    const call = JSON.stringify(e)
    const named = current.project.states.filter(state => call.includes(state.fileName))
    const before = []
    for (const { path } of named) before.push(await stamp($, path))
    const result = await next(e)
    for (const [i, { file, path }] of named.entries()) {
      if ((await stamp($, path)) !== before[i]) current.saved = file
    }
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

  on('classic.StopFailure', ($, e, next) => {
    isAfterLimit = e.error === 'rate_limit'
    return next(e)
  })

  // After a limit the app may send the turn again by itself, as if it were the
  // user. What this module submits does not pass here.
  on('prompt.submit', async ($, e, next) => {
    cancel($)
    const kind = e.origin?.kind
    fromUser = USERS.includes(kind) && (isAfterLimit && kind === 'sdk' ? 'perhaps' : true)
    isAfterLimit = false
    try {
      return await next(e)
    } finally {
      fromUser = false
    }
  })

  on('classic.UserPromptSubmit', ($, e, next) => next({ ...e, from_user: fromUser }))

  on('ui.render', { component: 'AbovePrompt' }, ($, e, next) => {
    if (!pending) return next(e)
    const { Box, Button, Text } = $.ui.resolve(e)
    const { saved, tokens, seconds } = pending
    const text =
      `${tokens} tokens, state saved: clearing in ${seconds} s, ` +
      `then going on from ${saved}. Any message cancels.`
    return h(
      Box,
      { gap: 'sm' },
      h(Text, {}, text),
      h(Button, { key: 'cancel', label: 'Cancel', onPress: () => cancel($) }),
    )
  })
}
