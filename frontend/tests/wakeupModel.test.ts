import assert from 'node:assert/strict'
import test from 'node:test'
import {
  POLL_INTERVAL_MS,
  STALL_POLL_INTERVAL_MS,
  STALL_THRESHOLD_MS,
  checkHealth,
  formatElapsed,
  getIgnitionStage,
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

test('getIgnitionStage progresses smoothly across hyperdrive cold-start phases', () => {
  const s0 = getIgnitionStage(0, 'waking', false)
  assert.equal(s0.stage, 0)
  assert.equal(s0.label, 'Priming thrusters')
  assert.ok(s0.intensity >= 0.14 && s0.intensity <= 0.3)

  const s1 = getIgnitionStage(6_000, 'waking', false)
  assert.equal(s1.stage, 1)
  assert.equal(s1.label, 'Igniting rear boosters')
  assert.ok(s1.intensity > 0.3 && s1.intensity <= 0.56)

  const s2 = getIgnitionStage(20_000, 'waking', false)
  assert.equal(s2.stage, 2)
  assert.equal(s2.label, 'Charging warp core')
  assert.ok(s2.intensity > 0.56 && s2.intensity <= 0.82)

  const s3 = getIgnitionStage(45_000, 'waking', false)
  assert.equal(s3.stage, 3)
  assert.equal(s3.label, 'Holding burn — awaiting clearance')
  assert.ok(s3.intensity >= 0.82 && s3.intensity <= 0.9)

  const stalled = getIgnitionStage(95_000, 'waking', true)
  assert.equal(stalled.stage, 3)
  assert.equal(stalled.intensity, 0.58)

  const ignited = getIgnitionStage(12_000, 'ignited', false)
  assert.equal(ignited.stage, 4)
  assert.equal(ignited.label, 'Hyperdrive engaged — jumping to desk')
  assert.equal(ignited.intensity, 1)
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
