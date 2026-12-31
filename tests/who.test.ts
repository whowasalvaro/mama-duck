import { expect, test } from 'claude-code/testing'

// Sends a prompt as the engine does and gives the `from_user` that the
// settings hooks beneath would read.
function world(on: any) {
  const heard: unknown[] = []
  on('classic.UserPromptSubmit', (_: any, e: any) => {
    heard.push(e.from_user)
    return {}
  })
  on('session.root', () => ({ value: '/project' }))
  on('fs.read', () => ({ deny: 'ENOENT' }))
  let $engine: any
  on('prompt.submit', async (_: any, e: any) => {
    await $engine.classic.UserPromptSubmit({ prompt: e.text })
    return { text: e.text }
  })
  return {
    async submit($: any, origin: object, text = 'Go on.') {
      $engine = $
      await $.prompt.submit({ text, origin })
      return heard.pop()
    },
    // A message that reaches the settings hooks and not `prompt.submit` here.
    async enter($: any, prompt: string) {
      await $.classic.UserPromptSubmit({ prompt })
      return heard.pop()
    },
  }
}

for (const kind of ['composer', 'bridge', 'slack-ping', 'sdk']) {
  test(`a message by ${kind} is the user's`, async ($, on) => {
    expect(await world(on).submit($, { kind })).toBe(true)
  })
}

for (const kind of ['task-notification', 'scheduled-trigger', 'peer', 'peer-send-message', 'auto-continuation', 'unclassified', 'plugin']) {
  test(`a message by ${kind} is not the user's`, async ($, on) => {
    expect(await world(on).submit($, { kind, name: 'other' })).toBe(false)
  })
}

// As the desktop app writes them, in the user's name, by its code (20.3155.2); the first three, seen in real sessions.
const VIEW = '<artifact-view-context artifact="https://claude.ai/artifact/x">\n{"mode":"edit"}\n</artifact-view-context>\n\n'
for (const [what, text, isTheirs] of [
  ['a note of the app', '<side-sessions-event id="1">\nresearch ended.\n</side-sessions-event>', false],
  ['one after a reminder', '<system-reminder>\nx\n</system-reminder>\n<ci-monitor-event>y</ci-monitor-event>', false],
  ['a message after a reminder', '<system-reminder>The time.</system-reminder>\nI am back.', true],
  ['a note of GitHub', '<github-webhook-activity>y</github-webhook-activity>\n<system-reminder>x</system-reminder>', false],
  ['a message with an artifact open', `${VIEW}I am back.`, true],
  ['a message about what they selected', '<terminal-selection>\nerror 7\n</terminal-selection>\nWhat is it?', true],
  ['a message that opens with text they pasted', '<pasted_content id="1">\nerror 7\n</pasted_content>\nWhat is it?', true],
  ['what it sends after a usage limit', 'I hit my usage limit while you were working, but it has reset now. Please continue from where you left off.', false],
  ['what it sends once the computer is awake', 'My computer went to sleep while you were working. Please continue from where you left off.', false],
  ['what it sends once open again', 'The app was quit while you were working. Please continue from where you left off.', false],
  ['what it sends after an error', 'Something went wrong while you were working. Please continue from where you left off.', false],
  ['what it sends after a summary', 'The context window filled up while you were working, so the conversation was compacted. Please continue from where you left off.', false],
  ['words like those', 'My computer went to sleep while you were working. Which pump was it?', true],
  ['words after a note of the app', '<ci-monitor-event>y</ci-monitor-event>\nI am back.', 'perhaps'],
  ['a tag that is not known', '<my-widget> is broken.', 'perhaps'],
] as [string, string, boolean | 'perhaps'][]) {
  test(`${what}: the user's, ${isTheirs}`, async ($, on) => {
    expect(await world(on).submit($, { kind: 'sdk' }, text)).toBe(isTheirs)
  })
}

test('a message from a channel, such as Telegram, is perhaps the user\'s', async ($, on) => {
  expect(await world(on).submit($, { kind: 'channel', server: 'telegram' })).toBe('perhaps')
})

test('a prompt that this module does not hear, as the one after a clear, is not taken for the last one', async ($, on) => {
  const w = world(on)
  expect(await w.submit($, { kind: 'composer' })).toBe(true)
  expect(await w.enter($, 'This session was cleared automatically.')).toBe(false)
})
