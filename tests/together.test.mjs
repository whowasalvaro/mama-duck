// The hooks and the module that clears, together: node tests/together.test.mjs
//
// When a long session is asked to save its state and when it is cleared depends
// on both, so here the real Python hooks and the real clear.js run in an engine
// that is not real, on a project in a temporary folder. A session is played as
// the engine would tell it, and what counts is whether it was asked for a save
// and whether it was cleared. One Python process runs all the hooks: on Windows
// each start of it takes a second or more, and test_hooks.py tests that.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import readline from 'node:readline'
import { after, describe, test } from 'node:test'
import { fileURLToPath, pathToFileURL } from 'node:url'

const PLUGIN = path.dirname(path.dirname(fileURLToPath(import.meta.url)))
const PYTHON = process.platform === 'win32' ? 'python' : 'python3'
const NAME = JSON.parse(fs.readFileSync(path.join(PLUGIN, '.claude-plugin/plugin.json'), 'utf-8')).name
const ROLES = { mama: { writes: ['**'] }, research: { writes: ['notes/**'], state: 'states/research.md' } }
const SETTINGS = { state: 'STATE.md', warnAt: 97_500, clearAt: 130_000, cancelSeconds: 10, lead: 'mama', roles: ROLES }
const BASE = fs.mkdtempSync(path.join(os.tmpdir(), 'together_'))
after(() => fs.rmSync(BASE, { recursive: true, force: true }))
globalThis.h = (type, props, ...inner) => ({ type, props, inner })

// Runs each hook as the program that it is, with its own environment, input and output.
const HOOKS = spawn(PYTHON, ['-B', '-c', `
import io, json, os, runpy, sys
sys.path.insert(0, sys.argv[1])
real = sys.stdout
for line in sys.stdin.buffer:
    hook, env, event = json.loads(line)
    os.environ.clear()
    os.environ.update(env)
    sys.stdin, sys.stdout = (io.TextIOWrapper(io.BytesIO(text)) for text in (json.dumps(event).encode(), b""))
    runpy.run_path(os.path.join(sys.argv[1], hook + ".py"), run_name="__main__")
    print(sys.stdout.buffer.getvalue().decode() or "{}", file=real, flush=True)
`, path.join(PLUGIN, 'hooks')], { stdio: ['pipe', 'pipe', 'inherit'] })
const waiting = []
readline.createInterface({ input: HOOKS.stdout }).on('line', said => waiting.shift()(JSON.parse(said)))
after(() => HOOKS.stdin.end())

const settled = () => new Promise(resolve => setTimeout(resolve, 20))

let worlds = 0

class World {
  static async open(role = 'mama', topic = '') {
    const w = new World()
    w.id = ++worlds
    w.root = path.join(BASE, `${w.id}`, 'my project')
    w.data = path.join(BASE, `${w.id}`, 'data')
    w.state = path.join(w.root, topic ? `states/${role}-${topic}.md` : ROLES[role].state ?? SETTINGS.state)
    for (const folder of [path.join(w.root, '.claude'), path.dirname(w.state), w.data]) fs.mkdirSync(folder, { recursive: true })
    w.settings(SETTINGS)
    if (!topic) fs.writeFileSync(w.state, '# State\n')
    Object.assign(w, { session: 's1', ids: 0, turn: null, timers: [], cleared: 0, prompts: [], toasts: [], lost: null, hooks: {} })
    const module = await import(`${pathToFileURL(path.join(PLUGIN, 'hooks/clear.js'))}?${w.id}`)
    module.register((name, a, b) => (w.hooks[name] = b ?? a))
    w.hold(20_000)
    await w.starts('startup')
    await w.says(topic ? `Role: ${role}: ${topic}` : `Role: ${role}`)
    await w.begins()
    await w.ends()
    return w
  }

  // There is a task under way, with a report that nobody has read, written some time ago.
  async reports() {
    this.settings({ ...SETTINGS, folders: { tasks: 'tasks' } })
    const file = path.join(this.root, 'tasks/1-pump.md')
    fs.mkdirSync(path.dirname(file))
    fs.writeFileSync(file, '---\nstatus: running\n---\n# Pump\n\n## Report\n\nDone: 8.\n')
    const old = new Date(Date.now() - 3_600_000)
    fs.utimesSync(file, old, old)
  }

  settings(settings) {
    fs.writeFileSync(path.join(this.root, `.claude/${NAME}.json`), JSON.stringify(settings))
  }

  // The engine tells the module of an event; `beneath` is what comes after it.
  tell(name, e, beneath = async () => ({})) {
    return this.hooks[name] ? this.hooks[name](this.engine, e, beneath) : beneath(e)
  }

  // Runs one Python hook. `lost` names one that does not run, as when it takes too long.
  async python(hook, event) {
    if (this.lost === hook) return {}
    const env = Object.fromEntries(Object.entries(process.env).filter(([key]) => !/^(CLAUDE|PYTHON)/.test(key)))
    Object.assign(env, { CLAUDE_PROJECT_DIR: this.root, CLAUDE_PLUGIN_DATA: this.data, CLAUDE_CODE_HOST_SESSION_ID: event.session_id ? 'local_mama' : 'local_1' })
    const given = { session_id: this.session, transcript_path: this.transcript, cwd: this.root, ...event }
    HOOKS.stdin.write(`${JSON.stringify([hook, env, given])}\n`)
    return new Promise(resolve => waiting.push(resolve))
  }

  get transcript() {
    return path.join(this.data, `${this.session}.jsonl`)
  }

  get engine() {
    const w = this
    return (w.$ ??= {
      plugin: { name: NAME },
      session: {
        root: async () => w.root.replaceAll('\\', '/'),
        id: async () => w.session,
        usage: async () => ({ context: { tokens: w.tokens } }),
        info: async () => ({ state: { status: 'idle' } }),
      },
      fs: {
        read: async file => fs.readFileSync(file, 'utf-8'),
        stat: async file => fs.statSync(file),
      },
      process: { hookEnv: async () => ({ CLAUDE_PLUGIN_DATA: w.data }) },
      ui: { toast: text => w.toasts.push(text), invalidate() {}, resolve: () => ({ Box: 'Box', Button: 'Button', Text: 'Text' }) },
      clock: {
        after(_, run) {
          const timer = { run, cancel: () => (w.timers = w.timers.filter(other => other !== timer)) }
          w.timers.push(timer)
          return timer
        },
      },
      command: {
        run: () => (w.clearing = (async () => {
          w.cleared += 1
          w.session = `s${w.cleared + 1}`
          w.hold(20_000)
          await w.starts('clear')
        })()),
      },
      prompt: { submit: async ({ text }) => w.prompts.push(text) },
      tool: { register: async () => {} },
    })
  }

  hold(tokens) {
    this.tokens = tokens
    fs.appendFileSync(this.transcript, `${JSON.stringify({ type: 'assistant', message: { usage: { input_tokens: tokens }, content: [] } })}\n`)
  }

  starts(source) {
    return this.tell('classic.SessionStart', { source }, e => this.python('start', { hook_event_name: 'SessionStart', ...e }))
  }

  // A message enters: over the turn that runs, if one does. `wait`: it does not go into that turn. `meanwhile`: what happens
  // while its hooks run.
  says(text, { kind = 'sdk', wait = false, meanwhile = async () => {} } = {}) {
    const e = { text, wait, origin: { kind }, ...(this.turn && { turnId: this.turn }) }
    return this.tell('prompt.submit', e, () =>
      this.tell('classic.UserPromptSubmit', { prompt: text }, async more => {
        await meanwhile()
        return this.python('start', { hook_event_name: 'UserPromptSubmit', ...more })
      }))
  }

  async begins() {
    this.turn = `t${++this.ids}`
    await this.tell('turn.start', { turnId: this.turn, text: '' })
    await this.asksModel()
  }

  // The next request of the turn, which has what was said until now.
  async asksModel() {
    if (!this.hooks['turn.step']) return
    const step = this.hooks['turn.step'](this.engine, { turnId: this.turn }, async function* () {})
    while (!(await step.next()).done);
  }

  // `fails`: the call is refused, and the file stays as it was. `meanwhile`: what happens as it writes.
  async saves({ fails = false, meanwhile = async () => {} } = {}) {
    const call = { file_path: this.state, content: 'x' }
    const id = `c${++this.ids}`
    await this.tell('tool.call', { tool: 'Write', ...call, tool_use_id: id }, async () => {
      await this.python('write', { hook_event_name: 'PreToolUse', tool_name: 'Write', tool_input: call, tool_use_id: id })
      if (fails) return { result: 'File has been modified since read', isError: true }
      this.writes()
      await meanwhile()
      return { result: {} }
    })
  }

  // Any other call, that gives back what `answer` says.
  calls(tool, input = {}, answer = { result: {} }) {
    return this.tell('tool.call', { tool, ...input, tool_use_id: `c${++this.ids}` }, async () => answer)
  }

  writes() {
    fs.appendFileSync(this.state, `${++this.ids}\n`)
  }

  // The turn ends, unless it is asked for something, which is kept in `asked`: true if that was to save the state.
  async ends() {
    const prompt_id = this.turn
    await this.tell('classic.Stop', { prompt_id, background_tasks: [] }, async e => {
      this.asked = (await this.python('end', { hook_event_name: 'Stop', ...e })).hookSpecificOutput?.additionalContext ?? ''
      return {}
    })
    if (this.asked) return this.asked.includes('Save the state')
    await this.completes('answer')
    return false
  }

  completes(reason) {
    const turnId = this.turn
    this.turn = null
    return this.tell('turn.complete', { turnId, reason })
  }

  // The margin to cancel is over.
  async waits() {
    for (const { run } of this.timers.splice(0)) run()
    await settled()
    await this.clearing
    await settled()
  }

  cancels() {
    const band = this.hooks['ui.render'](this.engine, {}, () => null)
    band.inner.find(part => part.type === 'Button').props.onPress()
  }

  // A whole turn that somebody else begins, at whose end the session holds some tokens. Gives whether a save was asked for.
  async goesOn(tokens, text = NOTE, kind = 'peer') {
    await this.says(text, { kind })
    await this.begins()
    this.hold(tokens)
    return this.ends()
  }

  // A turn in which the session saves its state at some tokens.
  async savesAt(tokens) {
    await this.begins()
    this.hold(tokens)
    await this.saves()
    this.hold(tokens + 1000)
    assert.equal(await this.ends(), false, 'it has just saved')
  }

  async isCleared(times, why) {
    await this.waits()
    assert.equal(this.cleared, times, why)
  }
}

const NOTE = '<cross-session-message from="local_2">\nTask 2 reported: done\n</cross-session-message>'
const VIEW = '<artifact-view-context artifact="https://claude.ai/artifact/x">\n{"mode":"edit"}\n</artifact-view-context>\n\n'
const ASLEEP = 'My computer went to sleep while you were working. Please continue from where you left off.' // the app writes it
const APP = '<system-reminder>\nThe session "research" you started (local_2) finished a turn.\n</system-reminder>\n' +
  '<side-sessions-event>None of the sessions you started is working now.</side-sessions-event>'

describe('a long session', { concurrency: 8 }, () => {
  test('is asked to save its state, then cleared, and goes on from that file', async () => {
    const w = await World.open()
    await w.begins()
    w.hold(131_000)
    assert.equal(await w.ends(), true)
    await w.saves()
    w.hold(133_000)
    assert.equal(await w.ends(), false)
    await w.isCleared(1)
    assert.match(w.prompts[0], /Read STATE\.md now\. If it says that the work is paused, or names no next work, say so in a line and wait/)
    assert.equal(await w.goesOn(131_000), true, 'long again: the save of before the clear is old')
    await w.isCleared(1)
  })

  // Seen in the app: saved at 273,040 tokens, and before the clear the late notes of two closed workers began another turn.
  for (const [whose, text, kind] of [['the app, sent as if by the user', APP, 'sdk'], ['the app, to go on by itself', ASLEEP, 'sdk'], ['a worker', NOTE, 'peer'], ['an alarm', 'Go on.', 'scheduled-trigger']]) {
    test(`is not asked again after a note of ${whose}`, async () => {
      const w = await World.open()
      await w.savesAt(273_040)
      assert.equal(await w.goesOn(276_635, text, kind), false)
      await w.isCleared(1)
    })
  }

  // Seen in a real session: saved at 118,430 tokens, cleared at 244,412.
  test('is asked again when much was done after the save', async () => {
    const w = await World.open()
    await w.savesAt(118_430)
    assert.equal(await w.goesOn(244_412), true)
    await w.saves()
    w.hold(300_000)
    assert.equal(await w.ends(), true, 'and after that one too, in the same turn')
    await w.saves()
    assert.equal(await w.ends(), false)
    await w.isCleared(1)
  })

  test('is asked again when it saved early in a turn that then did more than a tenth of clearAt', async () => {
    const w = await World.open()
    await w.begins()
    w.hold(118_000)
    await w.saves()
    w.hold(131_500)
    assert.equal(await w.ends(), true)
    await w.isCleared(0)
  })

  test('is asked again when git puts back the state as it was, after the save', async () => {
    const w = await World.open()
    await w.begins()
    w.hold(131_000)
    await w.saves()
    w.writes()
    assert.equal(await w.ends(), true)
    await w.isCleared(0)
  })

  test('is not asked again when the state is touched after the save and says the same', async () => {
    const w = await World.open()
    const touches = seconds => fs.utimesSync(w.state, new Date(Date.now() + seconds * 1000), new Date(Date.now() + seconds * 1000))
    await w.begins()
    w.hold(131_000)
    await w.saves()
    touches(5)
    assert.equal(await w.ends(), false)
    touches(10)
    await w.isCleared(1)
  })

  test('is not cleared when another session writes the state while the clear waits, and is asked again', async () => {
    const w = await World.open()
    await w.savesAt(131_000)
    w.writes()
    await w.isCleared(0)
    assert.match(w.toasts[0], /not cleared, because STATE\.md has changed/)
    assert.equal(await w.goesOn(133_000), true)
  })

  test('that is one more of its role is cleared once it has saved its own state, each time', async () => {
    const w = await World.open('research', 'pumps')
    for (const times of [1, 2]) {
      await w.begins()
      w.hold(131_000)
      assert.equal(await w.ends(), true)
      assert.match(w.asked, /goes on from states\/research-pumps\.md alone/)
      await w.saves()
      assert.equal(await w.ends(), false)
      await w.isCleared(times)
      assert.match(w.prompts.pop(), /Read states\/research-pumps\.md now/)
      await w.goesOn(30_000)
    }
  })

  test('that is left alone at its work saves in the state of the role, is cleared, and goes on from there', async () => {
    const w = await World.open('research', 'pumps')
    const mama = event => w.python(event.tool_name ? 'end' : 'start', { session_id: 'm1', ...event })
    fs.writeFileSync(w.state, 'Pump 3 is next.\n')
    fs.writeFileSync(path.join(w.root, 'states/research.md'), 'The valves are half done.\n')
    await mama({ hook_event_name: 'SessionStart', source: 'startup', session_title: 'mama' })
    await w.begins()
    w.hold(131_000)
    await mama({ hook_event_name: 'PostToolUse', tool_name: 'mcp__ccd_session_mgmt__set_session_title', tool_input: { session_id: 'local_1', title: 'research' }, tool_response: 'Renamed.' })
    assert.equal(await w.ends(), true)
    assert.match(w.asked, /What the others left is at its end.* goes on from states\/research\.md alone/)
    w.state = path.join(w.root, 'states/research.md')
    assert.match(fs.readFileSync(w.state, 'utf-8'), /^Pump 3 is next\.[^]*The valves are half done\./)
    await w.saves()
    assert.equal(await w.ends(), false)
    await w.isCleared(1)
    assert.match(w.prompts.pop(), /Read states\/research\.md now/)
  })

  test('that is given another topic at its work saves in the state of that topic, is cleared, and goes on from there', async () => {
    const w = await World.open('research', 'pumps')
    const mama = event => w.python(event.tool_name ? 'end' : 'start', { session_id: 'm1', ...event })
    fs.writeFileSync(w.state, 'Pump 3 is next.\n')
    await mama({ hook_event_name: 'SessionStart', source: 'startup', session_title: 'mama' })
    await w.begins()
    w.hold(131_000)
    await mama({ hook_event_name: 'PostToolUse', tool_name: 'mcp__ccd_session_mgmt__set_session_title', tool_input: { session_id: 'local_1', title: 'research: valves' }, tool_response: 'Renamed.' })
    assert.equal(await w.ends(), true)
    assert.match(w.asked, /goes on from states\/research-valves\.md alone/)
    assert.equal(fs.existsSync(w.state), false)
    w.state = path.join(w.root, 'states/research-valves.md')
    assert.equal(fs.readFileSync(w.state, 'utf-8'), 'Pump 3 is next.\n')
    await w.saves()
    assert.equal(await w.ends(), false)
    await w.isCleared(1)
    assert.match(w.prompts.pop(), /Read states\/research-valves\.md now/)
  })

  for (const [topic, other] of [['', 'research-pumps.md'], ['pumps', 'research.md'], ['pumps', 'research-valves.md']]) {
    test(`that is research${topic && `: ${topic}`} is not cleared when it writes ${other}`, async () => {
      const w = await World.open('research', topic)
      w.state = path.join(w.root, 'states', other)
      await w.begins()
      w.hold(131_000)
      await w.saves()
      assert.equal(await w.ends(), true)
      await w.isCleared(0)
    })
  }

  test('is asked again once its context was summarized', async () => {
    const w = await World.open()
    await w.savesAt(125_000)
    await w.starts('compact')
    w.hold(30_000)
    assert.equal(await w.goesOn(131_000), true)
    await w.isCleared(0)
  })

  for (const [what, breaks] of [
    ['the settings are no longer valid', w => w.settings({ ...SETTINGS, outside: { 'C:/data/**': ['nobody'] } })],
    ['its role is out of the settings', w => w.settings({ ...SETTINGS, roles: { mama: ROLES.mama } })],
    ['the hook at the end of the turn is lost', w => (w.lost = 'end')],
  ]) {
    test(`is not cleared on an old save when ${what}`, async () => {
      const w = await World.open('research')
      await w.savesAt(100_000)
      breaks(w)
      await w.goesOn(240_000)
      await w.isCleared(0)
    })
  }

  test('has not saved when its call fails and another session writes the state', async () => {
    const w = await World.open()
    await w.savesAt(60_000)
    await w.begins()
    w.hold(131_000)
    await w.saves({ fails: true })
    w.writes()
    assert.equal(await w.ends(), true)
    await w.isCleared(0)
  })

  test('is asked once in a turn if it cannot save', async () => {
    const w = await World.open()
    await w.begins()
    w.hold(131_000)
    assert.equal(await w.ends(), true)
    await w.saves({ fails: true })
    assert.equal(await w.ends(), false)
    await w.isCleared(0)
    assert.equal(await w.goesOn(135_000), true, 'and in the next one')
  })

  const DECISION = 'The pump is number 8.'
  for (const [when, play] of [
    ['before the call that saves, already on its way', async w => { await w.says(DECISION); await w.saves() }],
    ['while the call saves', w => w.saves({ meanwhile: () => w.says(DECISION) })],
    ['and a request goes out before the hooks of that message end', async w => { await w.says(DECISION, { meanwhile: () => w.asksModel() }); await w.saves() }],
    ['after the save', async w => { await w.saves(); await w.says(DECISION) }],
    ['after the save, and the hook of messages is lost', async w => { await w.saves(); w.lost = 'start'; await w.says(DECISION) }],
    ['after it was asked to save, and did', async w => { assert.equal(await w.ends(), true); await w.saves(); await w.says(DECISION) }],
  ]) {
    test(`is asked again when the user writes ${when}`, async () => {
      const w = await World.open()
      await w.begins()
      w.hold(131_000)
      await play(w)
      w.hold(133_000)
      assert.equal(await w.ends(), true)
      await w.asksModel()
      await w.saves()
      w.hold(135_000)
      assert.equal(await w.ends(), false, 'now the state has it')
      await w.isCleared(1)
    })
  }

  // Seen with `claude -p`: the decision came as the state was written, was added to it, and the state was asked for again.
  test('is not asked again when it saves after a request that has what the user wrote', async () => {
    const w = await World.open()
    await w.begins()
    w.hold(131_000)
    await w.says(DECISION)
    await w.asksModel()
    await w.saves()
    assert.equal(await w.ends(), false)
    await w.isCleared(1)
  })

  test('is asked again when what the user wrote waited for the next turn', async () => {
    const w = await World.open()
    await w.begins()
    w.hold(131_000)
    await w.says(DECISION, { wait: true })
    await w.asksModel()
    await w.saves()
    assert.equal(await w.ends(), false)
    await w.begins()
    w.hold(134_000)
    assert.equal(await w.ends(), true)
    await w.isCleared(0)
  })

  // With an artifact open, the app puts what is on screen before the words. Of a tag that is not known, nobody can tell.
  for (const [what, before] of [['what the app has on screen', VIEW], ['a tag that is not known', '<my-widget> is broken. ']]) {
    test(`is asked again when the user writes, and the message opens with ${what}`, async () => {
      const w = await World.open()
      await w.savesAt(131_000)
      assert.equal(await w.goesOn(134_000, before + DECISION, 'sdk'), true)
      await w.isCleared(0)
    })
  }

  const asks = ['AskUserQuestion', { questions: [{ question: 'Which pump?' }] }, { result: { answers: { 'Which pump?': '8' } } }]
  // What the engine and the app give back, word for word (2.1.358).
  const REFUSAL = "The user doesn't want to proceed with this tool use. The tool use was rejected (eg. if it was a file edit, the new_string was " +
    'NOT written to the file). To tell you how to proceed, the user said:\n'
  const refuses = tool => [tool, {}, { isError: true, result: 'x', text: REFUSAL + DECISION }]
  const answers = [
    ['answers a question', w => w.calls(...asks)],
    ['approves a plan', w => w.calls('ExitPlanMode', {}, { result: { plan: 'x' } })],
    ['refuses a plan with words', w => w.calls(...refuses('ExitPlanMode'))],
    ['refuses a permission with words', w => w.calls(...refuses('Bash'))],
    ['answers the form of a server', w => w.tell('classic.ElicitationResult', { action: 'accept' })],
  ]
  for (const [what, says] of answers) {
    test(`is asked again when the user ${what}, and only once`, async () => {
      const w = await World.open()
      await w.begins()
      w.hold(131_000)
      await w.saves()
      await w.asksModel()
      await says(w)
      await w.saves() // on its way when they answered
      await w.asksModel()
      w.hold(133_000)
      assert.equal(await w.ends(), true)
      await w.asksModel()
      await w.saves()
      assert.equal(await w.ends(), false)
      assert.equal(await w.goesOn(134_000), false, 'nor in the turn of a late note')
      await w.isCleared(1)
    })
  }

  test('is asked again when the user answers a question in a later turn', async () => {
    const w = await World.open()
    await w.savesAt(125_000)
    await w.says(NOTE, { kind: 'peer' })
    await w.begins()
    await w.calls(...asks)
    await w.asksModel()
    w.hold(130_000)
    assert.equal(await w.ends(), true)
    await w.isCleared(0)
  })

  for (const [what, call] of [['a permission is refused without a word', ['Bash', {}, { isError: true, result: 'x', text: 'Denied by user' }]],
    ['it reads a file with such words', ['Read', {}, { result: {}, text: REFUSAL }]]]) {
    test(`is not asked again when ${what}`, async () => {
      const w = await World.open()
      await w.begins()
      w.hold(131_000)
      await w.saves()
      await w.calls(...call)
      assert.equal(await w.ends(), false)
      await w.isCleared(1)
    })
  }

  test('is asked again when a save is some turns old, though each did little', async () => {
    const w = await World.open()
    await w.savesAt(119_000)
    const asked = []
    for (const tokens of [122_000, 125_000, 128_000, 131_000]) asked.push(await w.goesOn(tokens))
    assert.equal(asked.pop(), true)
    await w.isCleared(0)
  })

  test('is asked again when it was to end after its save and went on to something else', async () => {
    const w = await World.open()
    await w.reports()
    await w.begins()
    w.hold(118_500)
    await w.saves()
    assert.equal(await w.ends(), false)
    assert.match(w.asked, /1-pump\.md/)
    await w.asksModel()
    w.hold(131_000)
    assert.equal(await w.ends(), true)
    await w.isCleared(0)
  })

  test('is asked to check a report after the clear, not between its save and the clear', async () => {
    const w = await World.open()
    await w.reports()
    await w.begins()
    w.hold(131_000)
    assert.equal(await w.ends(), true)
    await w.asksModel()
    await w.saves()
    await w.ends()
    assert.equal(w.asked, '')
    await w.isCleared(1)
    await w.goesOn(30_000)
    assert.match(w.asked, /1-pump\.md/)
  })

  test('has the order of the absence in the state until the user writes, not the app, also after a usage limit', async () => {
    const w = await World.open()
    const isAway = () => fs.readFileSync(w.state, 'utf-8').includes('## The user is away')
    await w.says(`/${NAME}:nap`)
    await w.goesOn(30_000)
    await w.goesOn(31_000, ASLEEP, 'sdk')
    assert.equal(isAway(), true)
    await w.begins()
    await w.tell('classic.StopFailure', { error: 'rate_limit' })
    await w.completes('error')
    await w.says('Good morning.')
    assert.equal(isAway(), false)
  })

  // The tool `clear`, with which the skill `migrate` clears a session of any length.
  const asksForClear = async w => {
    w.hold(60_000)
    await w.begins()
    await w.saves()
    assert.match((await w.calls(`mcp__${NAME}__clear`)).result, /It is cleared 10 seconds after/)
  }

  test('is cleared when it asks for it, and the state says there too whether it goes on', async () => {
    const w = await World.open()
    await asksForClear(w)
    await w.ends()
    await w.isCleared(1)
    assert.match(w.prompts[0], /If it says that the work is paused/)
  })

  test('is cleared after a note of a worker, which only puts off the clear that it asked for', async () => {
    const w = await World.open()
    await asksForClear(w)
    await w.ends()
    await w.goesOn(61_000)
    await w.isCleared(1)
    await w.goesOn(30_000)
    await w.savesAt(60_000)
    await w.isCleared(1, 'it was asked for once')
  })

  test('is not cleared, nor is it said again, when a note comes after Cancel of the clear that it asked for', async () => {
    const w = await World.open()
    await asksForClear(w)
    await w.ends()
    w.cancels()
    await w.goesOn(61_000)
    await w.isCleared(0)
    assert.deepEqual(w.toasts, [])
  })

  test('is not cleared later when it was said that the clear that it asked for was not done', async () => {
    const w = await World.open()
    await asksForClear(w)
    await w.ends()
    w.writes()
    await w.isCleared(0)
    assert.match(w.toasts[0], /not cleared/)
    await w.savesAt(62_000)
    await w.isCleared(0)
    assert.equal(w.toasts.length, 1)
  })

  test('is told to save again when it asks for the clear and the state has changed since its save', async () => {
    const w = await World.open()
    w.hold(60_000)
    await w.begins()
    await w.saves()
    w.writes()
    assert.match((await w.calls(`mcp__${NAME}__clear`)).deny ?? '', /the file has changed since/)
  })

  test('is not cleared, though it saves again, when the user writes after it asked for the clear', async () => {
    const w = await World.open()
    await asksForClear(w)
    await w.says('Do not clear it yet: the pump is number 8.')
    await w.asksModel()
    await w.saves()
    await w.ends()
    await w.isCleared(0)
    assert.match(w.toasts[0], /not cleared, because you wrote/)
  })

  test('is asked again after a turn that the user stopped', async () => {
    const w = await World.open()
    await w.savesAt(125_000)
    await w.says(NOTE, { kind: 'peer' })
    await w.begins()
    w.hold(130_000)
    await w.completes('aborted')
    assert.equal(await w.goesOn(131_000), true)
    await w.isCleared(0)
  })

  for (const [what, source] of [['is cleared by the user', 'clear'], ['is summarized', 'compact']]) {
    test(`is not cleared if it ${what} while the clear waits`, async () => {
      const w = await World.open()
      await w.savesAt(131_000)
      w.hold(20_000)
      await w.starts(source)
      await w.isCleared(0)
    })
  }

  test('is not cleared when a note begins another turn as it is decided', async () => {
    const w = await World.open()
    await w.begins()
    w.hold(131_000)
    await w.saves()
    await w.tell('classic.Stop', { background_tasks: [] })
    const { session } = w.engine
    const usage = session.usage
    session.usage = async () => {
      session.usage = usage
      await w.says(NOTE, { kind: 'peer' })
      w.begins() // it has not begun whole
      return usage()
    }
    await w.completes('answer')
    await w.isCleared(0)
  })

  test('is not cleared when a message comes as the margin ends', async () => {
    const w = await World.open()
    await w.savesAt(131_000)
    const { session } = w.engine
    const info = session.info
    w.lost = 'start' // the clear does not wait for that hook
    session.info = async () => {
      await w.says(DECISION)
      return info()
    }
    await w.isCleared(0)
  })

  test('is not cleared after Cancel until the user writes', async () => {
    const w = await World.open()
    await w.savesAt(131_000)
    w.cancels()
    assert.equal(await w.goesOn(135_000), false)
    await w.isCleared(0, 'a note of a worker does not bring it back')
    assert.equal(await w.goesOn(136_000, DECISION, 'sdk'), true)
    await w.saves()
    assert.equal(await w.ends(), false)
    await w.isCleared(1)
  })

  for (const [what, happens] of [
    ['a message with which the app goes on by itself', w => w.goesOn(133_000, ASLEEP, 'sdk')],
    ['a summary', async w => {
      await w.starts('compact')
      w.hold(30_000)
      return w.goesOn(133_000)
    }],
  ]) {
    test(`is not cleared after Cancel and ${what}`, async () => {
      const w = await World.open()
      await w.savesAt(131_000)
      w.cancels()
      assert.equal(await happens(w), false)
      await w.isCleared(0)
      assert.equal(await w.goesOn(136_000, DECISION, 'sdk'), true)
    })
  }
})
