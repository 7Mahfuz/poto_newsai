import assert from 'node:assert/strict'
import test from 'node:test'
import {
  CLOSE_DELAY_MS,
  FOCUS_OPEN_DELAY_MS,
  HOVER_OPEN_DELAY_MS,
  TOOLTIP_OFFSET_PX,
  VIEWPORT_MARGIN_PX,
  WARM_SCRUB_WINDOW_MS,
  computeTooltipPosition,
  getOpenDelayMs,
  normalizeTip,
  resolveAuraColors,
} from '../src/lib/tooltipModel.ts'

test('normalizeTip formats string and object specs and handles disabledReason', () => {
  assert.equal(normalizeTip(undefined), null)
  assert.equal(normalizeTip(''), null)

  assert.deepEqual(normalizeTip('Collect new articles now'), {
    title: 'Collect new articles now',
    effect: 'default',
    tone: 'accent',
    side: 'auto',
  })

  const active = normalizeTip(
    {
      title: 'Save changes',
      description: 'Store edits and re-check wording.',
      disabledReason: 'Headline and body are required',
      effect: 'ai',
      shortcut: 'Ctrl S',
    },
    false,
  )
  assert.equal(active?.disabledReason, undefined)
  assert.equal(active?.effect, 'ai')
  assert.equal(active?.shortcut, 'Ctrl S')

  const disabled = normalizeTip(
    {
      title: 'Save changes',
      description: 'Store edits and re-check wording.',
      disabledReason: 'Headline and body are required',
    },
    true,
  )
  assert.equal(disabled?.disabledReason, 'Headline and body are required')
})

test('getOpenDelayMs returns cold delay, instant warm scrub, and fast focus delay', () => {
  assert.equal(CLOSE_DELAY_MS, 100)
  assert.equal(getOpenDelayMs('pointer', false, 0, 2_000), HOVER_OPEN_DELAY_MS)
  assert.equal(getOpenDelayMs('pointer', true, 0, 2_000), 0)
  assert.equal(getOpenDelayMs('pointer', false, 1_800, 1_800 + WARM_SCRUB_WINDOW_MS - 1), 0)
  assert.equal(getOpenDelayMs('pointer', false, 1_800, 1_800 + WARM_SCRUB_WINDOW_MS + 1), HOVER_OPEN_DELAY_MS)
  assert.equal(getOpenDelayMs('focus', false, 0, 2_000), FOCUS_OPEN_DELAY_MS)
  assert.equal(getOpenDelayMs('focus', true, 0, 2_000), 0)
})

test('computeTooltipPosition centers above trigger by default and flips near top edge', () => {
  const viewport = { width: 1200, height: 800 }
  const card = { width: 200, height: 60 }

  const centered = computeTooltipPosition({ left: 500, top: 300, width: 100, height: 40 }, card, viewport, 'auto')
  assert.equal(centered.side, 'top')
  assert.equal(centered.x, 450)
  assert.equal(centered.y, 300 - 60 - TOOLTIP_OFFSET_PX)
  assert.equal(centered.caretOffsetPx, 100)

  const nearTop = computeTooltipPosition({ left: 500, top: 20, width: 100, height: 40 }, card, viewport, 'top')
  assert.equal(nearTop.side, 'bottom')
  assert.equal(nearTop.y, 20 + 40 + TOOLTIP_OFFSET_PX)
})

test('computeTooltipPosition clamps horizontally near edges and tracks caret offset', () => {
  const viewport = { width: 1000, height: 800 }
  const card = { width: 240, height: 64 }

  const nearLeft = computeTooltipPosition({ left: 4, top: 240, width: 32, height: 32 }, card, viewport, 'top')
  assert.equal(nearLeft.x, VIEWPORT_MARGIN_PX)
  assert.ok(nearLeft.caretOffsetPx >= 14 && nearLeft.caretOffsetPx < 30)

  const nearRight = computeTooltipPosition({ left: 964, top: 240, width: 32, height: 32 }, card, viewport, 'top')
  assert.equal(nearRight.x, viewport.width - card.width - VIEWPORT_MARGIN_PX)
  assert.ok(nearRight.caretOffsetPx > card.width - 30 && nearRight.caretOffsetPx <= card.width - 14)
})

test('computeTooltipPosition respects left/right placement and flips if clipped', () => {
  const viewport = { width: 1200, height: 800 }
  const card = { width: 220, height: 60 }

  const right = computeTooltipPosition({ left: 20, top: 200, width: 180, height: 36 }, card, viewport, 'right')
  assert.equal(right.side, 'right')
  assert.equal(right.x, 20 + 180 + TOOLTIP_OFFSET_PX)

  const flipToLeft = computeTooltipPosition({ left: 1000, top: 200, width: 180, height: 36 }, card, viewport, 'right')
  assert.equal(flipToLeft.side, 'left')
  assert.equal(flipToLeft.x, 1000 - card.width - TOOLTIP_OFFSET_PX)
})

test('resolveAuraColors returns theme-calibrated hex pairs for accent and info tones', () => {
  const lightAccent = resolveAuraColors('light', 'accent')
  const darkInfo = resolveAuraColors('dark', 'info')
  assert.equal(lightAccent.primary, '#c15f3c')
  assert.equal(darkInfo.primary, '#7fb2e5')
})
