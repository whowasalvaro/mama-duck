import { expect, test } from 'claude-code/testing'

// Sends a prompt as the engine does and gives the `from_user` that the
// settings hooks beneath would read.
function world(on: any) {
  const heard: unknown[] = []
  on('classic.UserPromptSubmit', (_: any, e: any) => {
    heard.push(e.from_user)
    return {}
  })
  on('classic.StopFailure', () => ({}))
  on('session.root', () => ({ value: '/project' }))
  on('fs.read', () => ({ deny: 'ENOENT' }))
  let $engine: any
  on('prompt.submit', async (_: any, e: any) => {
    await $engine.classic.UserPromptSubmit({ prompt: e.text })
    return { text: e.text }
  })
  return {
    async submit($: any, origin: object) {
      $engine = $
      await $.prompt.submit({ text: 'Go on.', origin })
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

test('a prompt that this module does not hear, as the one after a clear, is not taken for the last one', async ($, on) => {
  const w = world(on)
  expect(await w.submit($, { kind: 'composer' })).toBe(true)
  expect(await w.enter($, 'This session was cleared automatically.')).toBe(false)
})

test('after a usage limit, what the app sends is perhaps the user\'s; the next message is', async ($, on) => {
  const w = world(on)
  await $.classic.StopFailure({ error: 'rate_limit' })
  expect(await w.submit($, { kind: 'sdk' })).toBe('perhaps')
  expect(await w.submit($, { kind: 'sdk' })).toBe(true)
  await $.classic.StopFailure({ error: 'rate_limit' })
  expect(await w.submit($, { kind: 'composer' })).toBe(true)
  await $.classic.StopFailure({ error: 'server_error' })
  expect(await w.submit($, { kind: 'sdk' })).toBe(true)
})
