import assert from 'node:assert/strict'
import test from 'node:test'
import { fromEditable, insertPictures, movePicture, pictureLine, removePicture, samePicture, setCaption, splitStory, storyPictures, storyRows, swapMain, toEditable, withoutPictures } from '../src/lib/bodyImages.ts'

const P = { url: 'https://img.test/a (1).jpg', caption: 'Lab. Photo: "TEDCO" (2026)', alt: 'A [lab]' }
const TEXT = 'One.\n\n## Two\n\n1. a\n\n   more\n\n2. b\n\n> x\n\n> y'

test('text splits into blocks, lists and quotes stay whole', () => {
  assert.deepEqual(splitStory(TEXT).map((b) => b.kind === 'text' && b.text), ['One.', '## Two', '1. a\n\n   more', '2. b', '> x\n\n> y'])
})

test('a placed picture is one line that reads back', () => {
  assert.equal(pictureLine(P), '![A lab](https://img.test/a%20%281%29.jpg "Lab. Photo: ”TEDCO” (2026)")')
  const body = insertPictures(TEXT, 1, [P, { ...P, url: 'https://img.test/b.jpg' }])
  assert.deepEqual(splitStory(body).map((b) => b.kind), ['text', 'picture', 'picture', 'text', 'text', 'text', 'text'])
  assert.ok(samePicture(storyPictures(body)[0].url, P.url))
  assert.equal(withoutPictures(body), TEXT)
})

test('move, caption and remove', () => {
  const body = insertPictures('a\n\nb\n\nc', 0, [{ ...P, alt: 'p' }])
  const at = (b: string) => splitStory(b).findIndex((x) => x.kind === 'picture')
  assert.equal(at(movePicture(body, 0, 2)), 1)
  assert.equal(at(movePicture(body, 0, 4)), 3)
  assert.equal(at(movePicture(movePicture(body, 0, 4), 3, 2)), 2)
  assert.equal(storyPictures(setCaption(body, 0, 'New'))[0].caption, 'New')
  assert.equal(removePicture(body, 0), 'a\n\nb\n\nc')
})

test('making a placed picture the main one swaps the two', () => {
  const [a, b, main] = ['a', 'b', 'm'].map((n) => ({ url: `https://img.test/${n}.jpg`, caption: n, alt: '' }))
  const body = insertPictures('x\n\ny', 1, [a, b])
  assert.deepEqual(storyPictures(swapMain(body, a.url, main)).map((p) => p.caption), ['m', 'b'])
  assert.deepEqual(storyPictures(swapMain(body, a.url, null)).map((p) => p.caption), ['b'])
  assert.deepEqual(storyPictures(swapMain(body, a.url, b)).map((p) => p.caption), ['b'])
  assert.equal(swapMain(body, main.url, a), body)
  assert.deepEqual(storyRows(splitStory(body)), [[0], [1, 2], [3]])
})

test('the text editor shows short picture lines and puts them back', () => {
  const body = insertPictures('a\n\nb', 1, [{ ...P, alt: 'p' }])
  const text = toEditable(body)
  assert.equal(text, 'a\n\n[Picture 1: Lab. Photo: ”TEDCO” (2026)]\n\nb')
  assert.equal(fromEditable(text, body), body)
  assert.equal(fromEditable('a\n[Picture 1]\nb\n\n[Picture 9]', body), `a\n\n${pictureLine({ ...P, alt: 'p' })}\n\nb\n\n[Picture 9]`)
  assert.equal(fromEditable('a\n\nb', body), 'a\n\nb')
})
