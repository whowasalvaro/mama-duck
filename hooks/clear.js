// Clears a long session as a turn ends, once it has saved the project's state,
// then starts it again from that state. With the tool `clear`, which it gives to
// Claude for the skill `migrate`, it clears one of any length. Whether the session
// then goes on or waits is for the state to say: this module cannot tell whether
// the user has paused the work.
//
// A project opts in with .claude/<name of this plugin>.json; settings.schema.json
// says what it holds. This module uses `state`, the file that says where the work
// stands, and `clearAt`, the two that a role may have of its own; and
// `cancelSeconds`. A session `role: topic` has another state, which no setting
// names: start.py notes it. Without the file this module does nothing. A session
// without a role, or whose role may not write the state, is never cleared:
// write.py knows it.
//
// It alone says whether a save counts. A second request to save costs little, and
// a clear on an old state loses work: so only a save that this session was seen to
// make counts, with little done after it, and until the file changes, the user says
// something or stops a turn, or the context is summarized. end.py asks for the
// others, as `save_due` tells it, and leaves what can wait for after a clear, as
// `is_clearing` does.
//
// It also tells the hook of UserPromptSubmit, in `from_user`, whether the user
// wrote the message: only a module hears that, and a plugin has only one.

const CLEAR_AT = 200_000 // tokens in the context
const CANCEL_SECONDS = 10
const OUTSIDE = /^([a-z]:|[\\/])|(^|[\\/])\.\.([\\/]|$)/i // a path that is not from the root
const USERS = ['composer', 'bridge', 'slack-ping', 'sdk'] // the terminal, the phone, Slack, the desktop app or `claude -p`
// The desktop app sends messages of its own as if by the user, and puts what they had on screen before what they write. These
// are the tags of each, and the texts with which it goes on by itself, as the code of its version 20.3155.2 has them. Another
// tag may be of either.
const REMINDERS = /<system-reminder>[^]*?<\/system-reminder>/g
const FROM_APP = /^<(ci-monitor-event|side-sessions-event|github-webhook-activity)[\s>][^]*<\/\1>$/
const ON_SCREEN = /^<(artifact-view-context|artifact-start-context|preview-annotation-context|launch-selected-element|mobile-simulator-selected-element|terminal-selection)[\s>]/
const RESUMES = /^(I hit my usage limit|My computer went to sleep|Something went wrong|The app was quit|The context window filled up) while you were working\b[^.]*\. Please continue from where you left off\.$/
const TAG = /^<[a-z]+(-[a-z]+)+[\s>]/
const ASKING = ['AskUserQuestion', 'ExitPlanMode'] // the tools that end with an answer of the user's
const REFUSED = 'the user said:' // in what the engine and the app give back for a call that they refuse with words

let turn = null // the main loop's turn: its id, the project, what still ran as it was to end, `doubts` when it asked for a clear
let saved = null // the last save that counts: its turn, the state, its path and text, the tokens held, and `isFresh`: true until that turn ends, or was to end and goes on
let doubts = 0 // the times that something has made the save made before it count no more
let isUnread = false // the user has written and the model request under way does not have it
let isInterrupted = false // the user has written while the turn ran: if the message waits, it begins the next one
let isHeld = false // the user has pressed Cancel: no clear until they write
let isToolGiven = false // Claude has the tool `clear`
let pending = null // the clear that is waiting out its margin
let isJustCleared = false
let isFaultTold = false // the user knows that the settings file is not valid
let floor = 0 // tokens the session held right after this module cleared it
let entering = null // the message that is entering: `isTheirs`, by the user (true, false or 'perhaps'); `isOver`, over a running turn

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
  const isValid = files.every(file => typeof file === 'string' && file.trim() && !OUTSIDE.test(file))
  const limits = new Map(Object.entries(roles ?? {}).map(([name, role]) => [name, role?.clearAt ?? clearAt]))
  if (!isValid || ![clearAt, ...limits.values()].every(limit => limit > 0) || !(cancelSeconds >= 0)) {
    if (!isFaultTold) $.ui.toast(`${$.plugin.name}: its settings file is not valid, so nothing will be cleared.`)
    isFaultTold = true
    return null
  }
  return { root, files, clearAt, limits, cancelSeconds }
}

// The states that a call names: those of the settings and that of this session,
// which is another once the session that directs gives it another topic.
async function statesNamed($, { root, files }, call) {
  const own = await noted($, 'state')
  return [...new Set([...files, own || files[0]])]
    .filter(file => call.includes(file.split(/[\\/]/).pop()))
    .map(file => ({ file, path: `${root}/${file}` }))
}

async function giveTool($, project) {
  if (!project || isToolGiven) return
  isToolGiven = true
  await $.tool.register({
    name: 'clear',
    description:
      'Clears this session when its turn ends. Only for when the user asks to clear it, and once its state is saved ' +
      'in this same turn, as the skill `migrate` says. The user has some seconds to cancel it. ' +
      'Afterwards the session has its role and the state again, and goes on from there or, if the state says that the work is paused, waits.',
  })
}

async function stamp($, path) {
  try {
    const { mtimeMs, size } = await $.fs.stat(path)
    return `${mtimeMs}:${size}`
  } catch {
    return 'missing'
  }
}

// What the Python hooks have noted of this session under a name, or null.
async function noted($, name) {
  try {
    const [session, env] = [await $.session.id(), await $.process.hookEnv()]
    return await $.fs.read(`${env.CLAUDE_PLUGIN_DATA}/sessions/${session.replace(/[^\w-]/g, '')}/${name}`)
  } catch {
    return null
  }
}

// Whether the hook of PreToolUse has noted this call as one that writes the
// state that this session saves. It knows the role and reads shell commands.
async function isSaving($, call, file) {
  return (await noted($, 'saving')) === `${call} ${file}`
}

async function tokensHeld($) {
  return (await $.session.usage()).context.tokens ?? 0
}

async function measureFloor($) {
  if (!isJustCleared) return
  isJustCleared = false
  floor = await tokensHeld($)
}

async function textOf($, path) {
  try {
    return await $.fs.read(path)
  } catch {
    return null
  }
}

// Another session, or git, may have written the state after this one saved it.
// Its text tells, not its date: a program that syncs the folder may touch it.
async function checkSaved($) {
  const last = saved
  if (last && (await textOf($, last.path)) !== last.text && saved === last) saved = null
}

// What it takes to decide as a turn ends: the tokens held and those at which the session is cleared.
async function measure($, project) {
  await measureFloor($)
  await checkSaved($)
  return [await tokensHeld($), project.limits.get(await noted($, 'role')) ?? project.clearAt]
}

function doubt() {
  saved = null
  doubts += 1
}

// What the user says is in no state saved by now, nor in one that is being
// written: the next request to the model is the first to have it.
function hear() {
  doubt()
  isUnread = true
}

// Whether the user wrote a message: true, false or 'perhaps'. What this module submits does not pass here.
function isByUser(kind, text) {
  const words = text.replace(REMINDERS, '').trim()
  if (kind === 'channel') return 'perhaps' // Telegram and the like, by an MCP server
  if (!USERS.includes(kind) || FROM_APP.test(words) || RESUMES.test(words)) return false
  return TAG.test(words) && !ON_SCREEN.test(words) ? 'perhaps' : true
}

// Null if no save is to be asked for. If one is, a text, and another text when it
// is to be asked for again in the same turn: that never depends on the save alone,
// or a save that cannot count would be asked for without end.
function saveDue(tokens, clearAt) {
  if (isHeld) return null
  if (tokens < saved?.tokens) saved = null // the context is another
  if (!saved) return `${doubts}`
  const little = clearAt / (saved.isFresh ? 10 : 20) // the end of the work that was saved, or more work
  return tokens - saved.tokens <= little ? null : `${doubts} ${saved.tokens}`
}

// Whether the session is cleared if the turn ends now with an answer. `running` is
// null when the engine did not say what runs: no clear then.
function isToClear({ running, askedAt }, tokens, clearAt) {
  if (isHeld || saveDue(tokens, clearAt) !== null || running?.length !== 0) return false
  return askedAt === doubts || (tokens >= clearAt && floor < clearAt)
}

function cancel($) {
  if (!pending) return
  pending.timer.cancel()
  pending = null
  $.ui.invalidate('ui.render')
}

// Decides, as a turn ends, whether the session is to be cleared.
async function considerClearing($, current, reason) {
  const [tokens, clearAt] = await measure($, current.project)
  // From here on nothing is waited for, so that no message comes in between.
  if (turn !== current || entering) return // another turn begins, and it is considered as that one ends
  const { project, askedAt } = current
  if (reason !== 'answer' || !isToClear(current, tokens, clearAt)) {
    if (askedAt !== null) {
      current.askedAt = null // what is said not to be done is not done later
      $.ui.toast(`${$.plugin.name}: not cleared, because you wrote, the turn was cut off, its state is old or something still runs.`)
    } else if (tokens >= clearAt && floor >= clearAt) {
      $.ui.toast(`${$.plugin.name}: not cleared. Once cleared it still held ${floor} tokens, over clearAt.`)
    }
    return
  }
  const clear = { state: saved.state, tokens, seconds: project.cancelSeconds }
  clear.timer = $.clock.after(clear.seconds * 1000, () => {
    clearAndGoOn($, clear).catch(error =>
      $.ui.toast(`${$.plugin.name}: the session was not cleared. ${error.message}`),
    )
  })
  pending = clear
  $.ui.invalidate('ui.render')
}

async function clearAndGoOn($, clear) {
  const { state } = await $.session.info()
  await checkSaved($)
  if (pending !== clear) return // cancelled, also while it looked
  pending = null
  $.ui.invalidate('ui.render')
  if (state && state.status !== 'idle') return
  if (!saved) {
    turn.askedAt = null
    $.ui.toast(`${$.plugin.name}: not cleared, because ${clear.state} has changed since this session saved it.`)
    return
  }
  await $.command.run({ command: 'clear' })
  doubt()
  isJustCleared = true
  await $.prompt.submit({
    text:
      `This session has been cleared: its context held ${clear.tokens} tokens. Read ${clear.state} now. ` +
      'If it says that the work is paused, or names no next work, say so in a line and wait for the user. ' +
      'If not, go on with the work that it says comes next.',
  })
}

export function register(on) {
  // When the settings are not valid the start hook says so: once is enough.
  on('classic.SessionStart', async ($, e, next) => {
    cancel($)
    doubt() // cleared or summarized: what was saved before is old, whatever the tokens say later
    if (e.source !== 'compact') isHeld = false
    const result = await next(e)
    const told = result?.additionalContext ?? []
    if (told.some(text => text.startsWith(`${$.plugin.name}: its settings file is not valid`))) isFaultTold = true
    return result
  })

  on('session.start', async ($, e, next) => {
    await giveTool($, await readProject($))
    return next(e)
  })

  on('turn.start', async ($, e, next) => {
    if (e.agentId === undefined) {
      cancel($)
      if (isInterrupted) doubt() // it may begin with a message that waited
      isUnread = isInterrupted = false
      if (saved) saved.isFresh = false
      const askedAt = turn?.askedAt === doubts ? doubts : null // a note only puts off a clear that was asked for
      turn = { id: e.turnId, project: null, running: null, askedAt } // at once: the one before may be still deciding
      turn.project = await readProject($)
      await giveTool($, turn.project) // the project was prepared after the session began
    }
    return next(e)
  })

  on('turn.step', async function* ($, e, next) {
    if (e.agentId === undefined) {
      isUnread = false
      if (turn?.running) { // it was to end, and was asked for something more
        turn.running = null
        if (saved) saved.isFresh = false
      }
    }
    return yield* next(e)
  })

  // Only a call of this session that writes its state, does not fail, and after
  // which the file is another counts as saving: another session may write it too.
  on('tool.call', async ($, e, next) => {
    const current = turn
    const isClear = e.tool === `mcp__${$.plugin.name}__clear`
    if (isClear) await checkSaved($)
    if (isClear && (!current || saved?.turn !== current.id || e.agentId !== undefined)) {
      return {
        deny:
          'Not cleared: this session has not saved its state in this turn, or the user has written or the file has changed since. Save it and call this again. ' +
          'If it has no state of its own to save, the user can type /clear.',
      }
    }
    if (isClear) {
      current.askedAt = doubts
      return { result: `It is cleared ${current.project.cancelSeconds} seconds after this turn ends, unless the user cancels it or writes. End the turn now.` }
    }
    if (!current?.project || e.agentId !== undefined) return next(e)
    await measureFloor($)
    const named = await statesNamed($, current.project, JSON.stringify(e))
    const [tokens, before] = [await tokensHeld($), []]
    for (const { path } of named) before.push(await stamp($, path))
    const result = await next(e)
    if (ASKING.includes(e.tool) || (result.isError && result.text?.includes(REFUSED))) hear()
    if (result.isError) return result
    for (const [i, { file, path }] of named.entries()) {
      if ((await stamp($, path)) === before[i] || !(await isSaving($, e.tool_use_id, file))) continue
      const text = await textOf($, path)
      if (!isUnread) saved = { turn: current.id, state: file, path, text, tokens, isFresh: true }
    }
    return result
  })

  on('classic.Stop', async ($, e, next) => {
    const current = turn
    if (!current?.project) return next(e)
    current.running = e.background_tasks ?? null
    const [tokens, clearAt] = await measure($, current.project)
    return next({ ...e, save_due: saveDue(tokens, clearAt), is_clearing: isToClear(current, tokens, clearAt) })
  })

  on('classic.ElicitationResult', ($, e, next) => {
    if (e.agent_id === undefined) hear() // they have answered the form of an MCP server
    return next(e)
  })

  on('turn.complete', async ($, e, next) => {
    const result = await next(e)
    if (e.agentId === undefined && e.reason === 'aborted') doubt() // why it was stopped is in no state
    if (e.agentId === undefined && e.turnId === turn?.id && turn.project) {
      await considerClearing($, turn, e.reason)
    }
    return result
  })

  on('prompt.submit', async ($, e, next) => {
    cancel($)
    const [isTheirs, isOver] = [isByUser(e.origin?.kind, e.text), e.turnId !== undefined]
    entering = { isTheirs, isOver }
    if (isTheirs) hear()
    if (isTheirs === true) isHeld = false
    if (isTheirs && isOver) isInterrupted = true
    try {
      return await next(e)
    } finally {
      entering = null
    }
  })

  on('classic.UserPromptSubmit', async ($, e, next) => {
    const { isTheirs, isOver } = entering ?? { isTheirs: false }
    try {
      return await next({ ...e, from_user: isTheirs })
    } finally {
      if (isTheirs && isOver) { // it enters now, and in the terminal a request may have gone out while its hooks ran
        hear()
        isInterrupted = true
      }
    }
  })

  on('ui.render', { component: 'AbovePrompt' }, ($, e, next) => {
    if (!pending) return next(e)
    const { Box, Button, Text } = $.ui.resolve(e)
    const { state, tokens, seconds } = pending
    const text = `${tokens} tokens, state saved: clearing in ${seconds} s, then reading ${state}. A message of yours cancels it.`
    return h(
      Box,
      { gap: 'sm' },
      h(Text, {}, text),
      h(Button, { key: 'cancel', label: 'Cancel', onPress: () => { cancel($); isHeld = true; turn.askedAt = null } }),
    )
  })
}
