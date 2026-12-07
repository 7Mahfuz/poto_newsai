import assert from 'node:assert/strict'
import test from 'node:test'
import {
  daysUntil,
  deadlineLabel,
  eventWhen,
  isWebLink,
  opportunitiesCsv,
  parseDay,
  regionSet,
  regionString,
} from '../src/lib/opportunities.ts'
import type { Opportunity } from '../src/lib/types.ts'

const TODAY = new Date(2026, 11, 5, 15, 30) // Dec 5 2026, mid-afternoon

const o = (over: Partial<Opportunity>): Opportunity => ({
  id: 1, kind: 'funding', status: 'approved', found_via: 'manual', title: 'Builder Fund',
  organizer: null, summary: null, details: null, eligibility: null, amount: null, deadline: null, event_date: null,
  location: null, region: null, apply_url: null, source_url: null, image_url: null, image_credit: null,
  closes_on: null, is_closed: false, stories: [], created_at: '', updated_at: '',
  ...over,
})

test('parseDay reads YYYY-MM-DD as a local date', () => {
  const d = parseDay('2026-12-05')!
  assert.equal(d.getFullYear(), 2026)
  assert.equal(d.getMonth(), 11)
  assert.equal(d.getDate(), 5)
  assert.equal(parseDay('nonsense'), null)
  assert.equal(parseDay(null), null)
})

test('daysUntil counts whole days from today regardless of the time', () => {
  assert.equal(daysUntil('2026-12-05', TODAY), 0)
  assert.equal(daysUntil('2026-12-06', TODAY), 1)
  assert.equal(daysUntil('2026-12-01', TODAY), -4)
})

test('deadlineLabel speaks plainly', () => {
  assert.deepEqual(deadlineLabel(o({}), TODAY), { text: 'No deadline stated', tone: 'none' })
  assert.deepEqual(deadlineLabel(o({ deadline: '2026-12-05', closes_on: '2026-12-05' }), TODAY), { text: 'Closes today', tone: 'urgent' })
  assert.deepEqual(deadlineLabel(o({ deadline: '2026-12-06', closes_on: '2026-12-06' }), TODAY), { text: 'Closes tomorrow', tone: 'urgent' })
  assert.equal(deadlineLabel(o({ deadline: '2026-12-11', closes_on: '2026-12-11' }), TODAY).text, 'Closes in 6 days')
  assert.equal(deadlineLabel(o({ deadline: '2026-12-25', closes_on: '2026-12-25' }), TODAY).tone, 'soon')
  assert.equal(deadlineLabel(o({ deadline: '2027-03-04', closes_on: '2027-03-04' }), TODAY).text, 'Closes Mar 4, 2027')
  assert.deepEqual(deadlineLabel(o({ deadline: '2026-11-30', closes_on: '2026-11-30' }), TODAY), { text: 'Closed Nov 30', tone: 'closed' })
  // A competition with only a pitch day
  assert.equal(deadlineLabel(o({ kind: 'pitch', event_date: '2026-12-08', closes_on: '2026-12-08' }), TODAY).text, 'Pitch day in 3 days')
  assert.equal(deadlineLabel(o({ kind: 'pitch', event_date: '2026-12-01', closes_on: '2026-12-01' }), TODAY).text, 'Ended Dec 1')
})

test('events count down to their day, not a registration deadline', () => {
  const ev = (over: Partial<Opportunity>) => o({ kind: 'event', ...over })
  assert.deepEqual(deadlineLabel(ev({ event_date: '2026-12-05', closes_on: '2026-12-05' }), TODAY), { text: 'Today', tone: 'urgent' })
  assert.equal(deadlineLabel(ev({ event_date: '2026-12-06', deadline: '2026-12-01', closes_on: '2026-12-06' }), TODAY).text, 'Tomorrow')
  assert.deepEqual(deadlineLabel(ev({ event_date: '2026-12-09', closes_on: '2026-12-09' }), TODAY), { text: 'In 4 days', tone: 'soon' })
  assert.equal(deadlineLabel(ev({ event_date: '2027-01-15', closes_on: '2027-01-15' }), TODAY).text, 'Jan 15, 2027')
  assert.deepEqual(deadlineLabel(ev({ event_date: '2026-12-01', closes_on: '2026-12-01' }), TODAY), { text: 'Ended Dec 1', tone: 'closed' })
  assert.deepEqual(deadlineLabel(ev({}), TODAY), { text: 'Date not stated', tone: 'none' })
})

test('eventWhen shows the weekday, and the time when known', () => {
  assert.equal(eventWhen('2026-12-12', '6:00 PM', TODAY), 'Sat, Dec 12 · 6:00 PM')
  assert.equal(eventWhen('2026-12-12', null, TODAY), 'Sat, Dec 12')
  assert.equal(eventWhen('2027-01-05', null, TODAY), 'Tue, Jan 5, 2027')
})

test('region helpers round-trip and keep National alone', () => {
  assert.equal(regionString(regionSet('dc, MD')), 'MD, DC')
  assert.equal(regionString(regionSet('National')), 'National')
  assert.equal(regionString(new Set(['National', 'MD'])), 'National')
  assert.equal(regionString(new Set()), null)
})

test('isWebLink wants a full address', () => {
  assert.ok(isWebLink('https://tedco.com/apply'))
  assert.ok(!isWebLink('tedco.com/apply'))
  assert.ok(!isWebLink('https://'))
})

test('CSV escapes commas, quotes and new lines and starts with a BOM', () => {
  const csv = opportunitiesCsv([o({ title: 'Fund, "Big"', summary: 'Line 1\nLine 2', amount: '$5,000', deadline: '2027-01-02' })])
  assert.ok(csv.startsWith('﻿Type,Status,Name'))
  assert.ok(csv.includes('Funding,Live,"Fund, ""Big""",,"$5,000",2027-01-02'))
  assert.ok(csv.includes('"Line 1\nLine 2"'))
})
