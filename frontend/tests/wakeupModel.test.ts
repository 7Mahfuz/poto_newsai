import assert from 'node:assert/strict'
import test from 'node:test'
import {
  POLL_INTERVAL_MS,
  PRESS_STEPS,
  STALL_POLL_INTERVAL_MS,
  STALL_THRESHOLD_MS,
  checkHealth,
  formatElapsed,
  getPressStage,
  isWakeupPreview,
  nextPollDelayMs,
} from '../src/components/wakeup/wakeupModel.ts'

test('isWakeupPreview parses wakeup query flag cleanly', () => {
  assert.equal(isWakeupPreview(''), false)
  assert.equal(isWakeupPreview('?foo=bar'), false)
  assert.equal(isWakeupPreview('?wakeup=0'), false)
  assert.equal(isWakeupPreview('?wakeup=1'), true)
  assert.equal(isWakeupPreview('?foo=1&wakeup=true'), true)
})

test('formatElapsed formats whole seconds as MM:SS', () => {
  assert.equal(formatElapsed(0), '00:00')
  assert.equal(formatElapsed(4_900), '00:04')
  assert.equal(formatElapsed(14_000), '00:14')
  assert.equal(formatElapsed(65_000), '01:05')
})

test('getPressStage walks the newsroom steps across a cold start', () => {
  const s0 = getPressStage(0, 'waking', false)
  assert.equal(s0.stage, 0)
  assert.equal(s0.label, PRESS_STEPS[0])
  assert.equal(s0.progress, 0)

  const s1 = getPressStage(9_000, 'waking', false)
  assert.equal(s1.stage, 1)
  assert.equal(s1.label, 'Pulling sources')
  assert.ok(Math.abs(s1.progress - 0.5) < 1e-9)

  const s2 = getPressStage(20_000, 'waking', false)
  assert.equal(s2.stage, 2)
  assert.equal(s2.label, 'Ranking stories')
  assert.ok(s2.progress > 0 && s2.progress < 1)

  const s3 = getPressStage(45_000, 'waking', false)
  assert.equal(s3.stage, 3)
  assert.equal(s3.label, 'Setting the page')
  assert.ok(s3.progress > 0 && s3.progress < 0.9)
  // Last step never claims completion while still waiting.
  assert.ok(getPressStage(10 * 60_000, 'waking', false).progress <= 0.9)

  const stalled = getPressStage(95_000, 'waking', true)
  assert.equal(stalled.stage, 3)
  assert.equal(stalled.label, 'Holding the front page')

  const printed = getPressStage(12_000, 'ignited', false)
  assert.equal(printed.stage, 4)
  assert.equal(printed.progress, 1)
})

test('nextPollDelayMs backs off gently after stall threshold', () => {
  assert.equal(nextPollDelayMs(10_000), POLL_INTERVAL_MS)
  assert.equal(nextPollDelayMs(STALL_THRESHOLD_MS), STALL_POLL_INTERVAL_MS)
})

test('checkHealth returns true only for 200 OK JSON { ok: true }', async () => {
  let receivedUrl = ''
  let receivedCache: string | undefined
  const okFetch: typeof fetch = async (input, init) => {
    receivedUrl = String(input)
    receivedCache = init?.cache
    return new Response(JSON.stringify({ ok: true }), {
      status: 200,
      headers: { 'content-type': 'application/json' },
    })
  }
  assert.equal(await checkHealth('https://api.example.com', undefined, okFetch), true)
  assert.equal(receivedUrl, 'https://api.example.com/api/health')
  assert.equal(receivedCache, 'no-store')

  const notOkBody: typeof fetch = async () =>
    new Response(JSON.stringify({ ok: false }), { status: 200 })
  assert.equal(await checkHealth('', undefined, notOkBody), false)

  const badGatewayHtml: typeof fetch = async () =>
    new Response('<html>Waking up...</html>', { status: 502 })
  assert.equal(await checkHealth('', undefined, badGatewayHtml), false)

  const networkError: typeof fetch = async () => {
    throw new TypeError('Failed to fetch')
  }
  assert.equal(await checkHealth('', undefined, networkError), false)
})
