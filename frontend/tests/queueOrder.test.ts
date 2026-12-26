import assert from 'node:assert/strict'
import { test } from 'node:test'
import { neighbour } from '../src/lib/queueOrder.ts'

test('goes to the next and previous draft in the list order', () => {
  assert.equal(neighbour([5, 9, 2], [], 9, 1), 2)
  assert.equal(neighbour([5, 9, 2], [], 9, -1), 5)
})

test('skips drafts already decided', () => {
  assert.equal(neighbour([5, 9, 2, 7], [2], 9, 1), 7)
  assert.equal(neighbour([5, 9, 2], [5], 9, -1), null)
})

test('stops at both ends of the list', () => {
  assert.equal(neighbour([5, 9], [], 9, 1), null)
  assert.equal(neighbour([5, 9], [], 5, -1), null)
  assert.equal(neighbour([], [], 5, 1), null)
})

test('a draft that is not on the list goes on to the first waiting one', () => {
  assert.equal(neighbour([5, 9], [5], 1, 1), 9)
  assert.equal(neighbour([5, 9], [], 1, -1), null)
})
