import assert from 'node:assert/strict'
import test from 'node:test'
import { MAX_PART_BYTES, canSendWhole, fileKey, longDuration, looksLikeVideo, planParts } from '../src/lib/mediaPlan.ts'

test('planParts covers the whole recording without gaps', () => {
  const parts = planParts(3 * 3600 + 125, 600)
  assert.equal(parts[0].start, 0)
  assert.equal(parts.at(-1)!.end, 3 * 3600 + 125)
  for (let i = 1; i < parts.length; i++) assert.equal(parts[i].start, parts[i - 1].end)
  parts.forEach((p, i) => assert.equal(p.n, i + 1))
  assert.ok(parts.every((p) => p.end - p.start <= 600 + 60))
})

test('planParts joins a short last bit to the part before it', () => {
  assert.deepEqual(planParts(630, 600), [{ n: 1, start: 0, end: 630 }])
  assert.deepEqual(planParts(700, 600), [
    { n: 1, start: 0, end: 600 },
    { n: 2, start: 600, end: 700 },
  ])
})

test('planParts handles empty and unknown durations', () => {
  assert.deepEqual(planParts(0, 600), [])
  assert.deepEqual(planParts(Number.NaN, 600), [])
  assert.deepEqual(planParts(45, 600), [{ n: 1, start: 0, end: 45 }])
})

test('canSendWhole: small audio goes as it is, video and big files are cut', () => {
  assert.equal(canSendWhole({ name: 'talk.mp3', type: 'audio/mpeg', size: 5_000_000 }), true)
  assert.equal(canSendWhole({ name: 'talk.mp3', type: 'audio/mpeg', size: MAX_PART_BYTES + 1 }), false)
  assert.equal(canSendWhole({ name: 'clip.mp4', type: 'video/mp4', size: 3_000_000 }), false)
  assert.equal(canSendWhole({ name: 'memo.amr', type: 'audio/amr', size: 100_000 }), false)
  assert.equal(canSendWhole({ name: 'memo.M4A', type: '', size: 100_000 }), true)
})

test('looksLikeVideo, longDuration and fileKey', () => {
  assert.equal(looksLikeVideo({ name: 'a.mov', type: '' }), true)
  assert.equal(looksLikeVideo({ name: 'a.m4a', type: 'audio/mp4' }), false)
  assert.equal(looksLikeVideo({ name: 'a.mp4', type: 'audio/mp4' }), false)
  assert.equal(longDuration(95), '2 min')
  assert.equal(longDuration(3725), '1 h 2 min')
  assert.equal(longDuration(7200), '2 h')
  assert.equal(longDuration(null), '')
  assert.equal(fileKey(3, { name: 'a.mp3', size: 10, lastModified: 5 }), '3:a.mp3:10:5')
})
