# Editorial Tooltips & Lazy Three.js Shader Aura Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace all generic native `title` tooltips and add cohesive, rich two-part editorial tooltips across every interactive control in NewsAI, backed by a single lazy-loaded Three.js WebGL shader aura & micro-spark canvas on hero and AI actions.

**Architecture:** A singleton `<TooltipProvider>` wraps `<ConfirmProvider>` and `<App />` in `main.tsx`, managing one active tooltip at a time via a pure timing & viewport-clamping state machine (`tooltipModel.ts`). Tooltips render inside a `popover="manual"` Top-Layer portal (`Tooltip.tsx`) so they float cleanly above native `<dialog>.showModal()` backdrops, while featured `effect="ai"` / `effect="hero"` triggers lazily import a shared transparent `<TooltipAuraCanvas>` (`tooltipAuraScene.ts`) that pauses its `rAF` loop whenever idle.

**Tech Stack:** React 19 (`^19.3.1`), TypeScript (`~7.0.2`), Tailwind CSS v4, `motion/react` (`^14.14.0`), `three` (`^0.174.0`) + `@types/three`, `lucide-react`, `oxlint`, Node 22 native `--test` runner.

## Global Constraints

- Respect `frontend/tsconfig.app.json` (`erasableSyntaxOnly: true`, `verbatimModuleSyntax: true`, `noUnusedLocals: true`, `noUnusedParameters: true`) — no `enum`, no constructor parameter properties, always use `import type` for types.
- Respect `frontend/.oxlintrc.json` (`react/rules-of-hooks: error`, `react/only-export-components: warn`) — keep pure `.ts` helpers/types separate from `.tsx` React component modules.
- Keep `three` exclusively behind a dynamic `import()` inside `Tooltip.tsx` (`React.lazy(() => import('./TooltipAuraCanvas'))`) so initial page loads and standard tooltips never download `three`.
- Every tooltip must remove its element's native DOM `title="..."` attribute while preserving `aria-label` on icon-only controls and linking `aria-describedby` when open.
- Honor `prefers-reduced-motion: reduce`, handle disabled `<button disabled>` triggers via an interactive wrapper so locked reasons display on hover/focus, and cleanly dispose WebGL resources on unmount.
- Verify with `npm test`, `npm run lint`, `npm run build` (`tsc -b && vite build`), zero-`title=` grep, and live browser checks.

---

### Task 1: Pure Tooltip Timing, Normalization & Placement Model (TDD)

**Files:**
- Create: `frontend/src/lib/tooltipModel.ts`
- Create: `frontend/tests/tooltipModel.test.ts`

**Interfaces:**
- Produces from `frontend/src/lib/tooltipModel.ts`:
  - Types: `TooltipEffect = 'default' | 'ai' | 'hero'`, `TooltipTone = 'accent' | 'info'`, `TooltipSide = 'top' | 'bottom' | 'left' | 'right' | 'auto'`, `ResolvedSide = 'top' | 'bottom' | 'left' | 'right'`
  - Types: `TipSpec = { title: string; description?: string; shortcut?: string; side?: TooltipSide; effect?: TooltipEffect; tone?: TooltipTone; disabledReason?: string }`, `TipProp = string | TipSpec`
  - Types: `TooltipRect = { left: number; top: number; width: number; height: number }`, `TooltipSize = { width: number; height: number }`, `TooltipPlacementResult = { side: ResolvedSide; x: number; y: number; caretOffsetPx: number }`
  - Types: `AuraColors = { primary: string; secondary: string }`
  - Constants: `HOVER_OPEN_DELAY_MS = 280`, `FOCUS_OPEN_DELAY_MS = 80`, `WARM_SCRUB_WINDOW_MS = 400`, `CLOSE_DELAY_MS = 100`, `TOOLTIP_OFFSET_PX = 10`, `VIEWPORT_MARGIN_PX = 12`
  - Functions:
    - `normalizeTip(tip: TipProp | undefined | null, disabled?: boolean): TipSpec | null`
    - `getOpenDelayMs(source: 'pointer' | 'focus', hasActive: boolean, lastClosedAt: number, now: number): number`
    - `computeTooltipPosition(anchor: TooltipRect, card: TooltipSize, viewport: TooltipSize, preferredSide?: TooltipSide): TooltipPlacementResult`
    - `resolveAuraColors(theme: 'light' | 'dark', tone: TooltipTone): AuraColors`

- [ ] **Step 1: Write the failing unit tests in `frontend/tests/tooltipModel.test.ts`**

```ts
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run from `frontend/`:

```powershell
npm test
```

Expected: FAIL because `../src/lib/tooltipModel.ts` does not exist yet.

- [ ] **Step 3: Implement `frontend/src/lib/tooltipModel.ts`**

```ts
export type TooltipEffect = 'default' | 'ai' | 'hero'
export type TooltipTone = 'accent' | 'info'
export type TooltipSide = 'top' | 'bottom' | 'left' | 'right' | 'auto'
export type ResolvedSide = 'top' | 'bottom' | 'left' | 'right'

export interface TipSpec {
  title: string
  description?: string
  shortcut?: string
  side?: TooltipSide
  effect?: TooltipEffect
  tone?: TooltipTone
  disabledReason?: string
}

export type TipProp = string | TipSpec

export interface TooltipRect {
  left: number
  top: number
  width: number
  height: number
}

export interface TooltipSize {
  width: number
  height: number
}

export interface TooltipPlacementResult {
  side: ResolvedSide
  x: number
  y: number
  caretOffsetPx: number
}

export interface AuraColors {
  primary: string
  secondary: string
}

export const HOVER_OPEN_DELAY_MS = 280
export const FOCUS_OPEN_DELAY_MS = 80
export const WARM_SCRUB_WINDOW_MS = 400
export const CLOSE_DELAY_MS = 100
export const TOOLTIP_OFFSET_PX = 10
export const VIEWPORT_MARGIN_PX = 12

const CARET_SAFE_INSET = 14

export function normalizeTip(tip: TipProp | undefined | null, disabled = false): TipSpec | null {
  if (!tip) return null
  if (typeof tip === 'string') {
    const title = tip.trim()
    if (!title) return null
    return { title, effect: 'default', tone: 'accent', side: 'auto' }
  }
  const title = tip.title.trim()
  if (!title) return null
  return {
    title,
    description: tip.description?.trim() || undefined,
    shortcut: tip.shortcut?.trim() || undefined,
    side: tip.side ?? 'auto',
    effect: tip.effect ?? 'default',
    tone: tip.tone ?? 'accent',
    disabledReason: disabled ? tip.disabledReason?.trim() || undefined : undefined,
  }
}

export function getOpenDelayMs(
  source: 'pointer' | 'focus',
  hasActive: boolean,
  lastClosedAt: number,
  now: number,
): number {
  if (hasActive) return 0
  if (source === 'pointer' && lastClosedAt > 0 && now - lastClosedAt < WARM_SCRUB_WINDOW_MS) {
    return 0
  }
  return source === 'focus' ? FOCUS_OPEN_DELAY_MS : HOVER_OPEN_DELAY_MS
}

function clamp(v: number, min: number, max: number): number {
  return max < min ? min : Math.min(max, Math.max(min, v))
}

function fitsSide(side: ResolvedSide, anchor: TooltipRect, card: TooltipSize, viewport: TooltipSize): boolean {
  const m = VIEWPORT_MARGIN_PX
  const gap = TOOLTIP_OFFSET_PX
  if (side === 'top') return anchor.top - gap - card.height >= m
  if (side === 'bottom') return anchor.top + anchor.height + gap + card.height <= viewport.height - m
  if (side === 'left') return anchor.left - gap - card.width >= m
  return anchor.left + anchor.width + gap + card.width <= viewport.width - m
}

function sideOrder(preferred: TooltipSide): ResolvedSide[] {
  if (preferred === 'top' || preferred === 'auto') return ['top', 'bottom', 'right', 'left']
  if (preferred === 'bottom') return ['bottom', 'top', 'right', 'left']
  if (preferred === 'right') return ['right', 'left', 'top', 'bottom']
  return ['left', 'right', 'top', 'bottom']
}

function fallbackBestSide(anchor: TooltipRect, viewport: TooltipSize): ResolvedSide {
  const space: Record<ResolvedSide, number> = {
    top: anchor.top,
    bottom: viewport.height - (anchor.top + anchor.height),
    left: anchor.left,
    right: viewport.width - (anchor.left + anchor.width),
  }
  return (['top', 'bottom', 'right', 'left'] as const).reduce((best, s) => (space[s] > space[best] ? s : best), 'top')
}

export function computeTooltipPosition(
  anchor: TooltipRect,
  card: TooltipSize,
  viewport: TooltipSize,
  preferredSide: TooltipSide = 'auto',
): TooltipPlacementResult {
  const order = sideOrder(preferredSide)
  const side = order.find((s) => fitsSide(s, anchor, card, viewport)) ?? fallbackBestSide(anchor, viewport)

  const m = VIEWPORT_MARGIN_PX
  const gap = TOOLTIP_OFFSET_PX
  const anchorCenterX = anchor.left + anchor.width / 2
  const anchorCenterY = anchor.top + anchor.height / 2

  let rawX = anchorCenterX - card.width / 2
  let rawY = anchorCenterY - card.height / 2

  if (side === 'top') rawY = anchor.top - gap - card.height
  else if (side === 'bottom') rawY = anchor.top + anchor.height + gap
  else if (side === 'left') rawX = anchor.left - gap - card.width
  else rawX = anchor.left + anchor.width + gap

  const x = Math.round(clamp(rawX, m, viewport.width - card.width - m))
  const y = Math.round(clamp(rawY, m, viewport.height - card.height - m))

  const caretOffsetPx =
    side === 'top' || side === 'bottom'
      ? Math.round(clamp(anchorCenterX - x, CARET_SAFE_INSET, Math.max(CARET_SAFE_INSET, card.width - CARET_SAFE_INSET)))
      : Math.round(clamp(anchorCenterY - y, CARET_SAFE_INSET, Math.max(CARET_SAFE_INSET, card.height - CARET_SAFE_INSET)))

  return { side, x, y, caretOffsetPx }
}

export function resolveAuraColors(theme: 'light' | 'dark', tone: TooltipTone): AuraColors {
  if (tone === 'info') {
    return theme === 'dark'
      ? { primary: '#7fb2e5', secondary: '#b5a2f2' }
      : { primary: '#2f6fa8', secondary: '#7b5bc9' }
  }
  return theme === 'dark'
    ? { primary: '#d97757', secondary: '#ffe39f' }
    : { primary: '#c15f3c', secondary: '#f09d51' }
}
```

- [ ] **Step 4: Run tests and lint to verify Task 1 passes**

Run from `frontend/`:

```powershell
npm test; npm run lint
```

Expected: All 5 unit tests PASS; `oxlint` reports 0 errors.

- [ ] **Step 5: Commit Task 1**

```powershell
git add frontend/src/lib/tooltipModel.ts frontend/tests/tooltipModel.test.ts; git commit -m "feat(frontend): add pure tooltip timing and placement model"
```

---

### Task 2: Lazy Three.js Shader Aura Scene & Canvas

**Files:**
- Create: `frontend/src/components/tooltipAuraScene.ts`
- Create: `frontend/src/components/TooltipAuraCanvas.tsx`

**Interfaces:**
- Consumes from `frontend/src/lib/tooltipModel.ts`: `TooltipTone`, `resolveAuraColors`
- Produces from `frontend/src/components/tooltipAuraScene.ts`:
  - `TooltipAuraTarget = { active: boolean; x: number; y: number; width: number; height: number; tone: TooltipTone; theme: 'light' | 'dark' }`
  - `TooltipAuraSceneHandle = { setTarget: (target: TooltipAuraTarget) => void; setReducedMotion: (reduced: boolean) => void; resize: (width: number, height: number, dpr: number) => void; dispose: () => void }`
  - `createTooltipAuraScene(canvas: HTMLCanvasElement): TooltipAuraSceneHandle`
- Produces from `frontend/src/components/TooltipAuraCanvas.tsx`:
  - `TooltipAuraCanvas` default/named React component taking `{ target: TooltipAuraTarget; onUnsupported?: () => void }`

- [ ] **Step 1: Create `frontend/src/components/tooltipAuraScene.ts`**

```ts
import {
  AdditiveBlending,
  BufferAttribute,
  BufferGeometry,
  CanvasTexture,
  Color,
  Mesh,
  OrthographicCamera,
  PlaneGeometry,
  Points,
  PointsMaterial,
  Scene,
  ShaderMaterial,
  SRGBColorSpace,
  Vector2,
  Vector4,
  WebGLRenderer,
} from 'three'
import { resolveAuraColors } from '../lib/tooltipModel'
import type { TooltipTone } from '../lib/tooltipModel'

export interface TooltipAuraTarget {
  active: boolean
  x: number
  y: number
  width: number
  height: number
  tone: TooltipTone
  theme: 'light' | 'dark'
}

export interface TooltipAuraSceneHandle {
  setTarget: (target: TooltipAuraTarget) => void
  setReducedMotion: (reduced: boolean) => void
  resize: (width: number, height: number, dpr: number) => void
  dispose: () => void
}

const HALO_VERT = /* glsl */ `
varying vec2 vUv;
void main() {
  vUv = uv;
  gl_Position = vec4(position.xy, 0.0, 1.0);
}
`

const HALO_FRAG = /* glsl */ `
uniform vec2 uResolution;
uniform vec4 uBox;
uniform float uTime;
uniform float uOpacity;
uniform vec3 uPrimary;
uniform vec3 uSecondary;
varying vec2 vUv;

float sdRoundBox(vec2 p, vec2 b, float r) {
  vec2 q = abs(p) - b + vec2(r);
  return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r;
}

void main() {
  if (uOpacity <= 0.002) discard;
  vec2 pixel = vec2(vUv.x * uResolution.x, (1.0 - vUv.y) * uResolution.y);
  vec2 rel = pixel - uBox.xy;
  float dist = sdRoundBox(rel, uBox.zw, 12.0);
  float outside = max(dist, 0.0);

  float breathe = 0.88 + 0.12 * sin(uTime * 2.4);
  float angle = atan(rel.y, rel.x);
  float shimmer = 0.5 + 0.5 * sin(angle * 2.0 - uTime * 2.1);

  float rim = exp(-abs(dist - 1.0) * 0.36) * 0.48;
  float halo = exp(-outside * 0.055) * 0.42 * breathe;
  float mask = smoothstep(-8.0, 2.0, dist);

  vec3 col = mix(uPrimary, uSecondary, shimmer * 0.55 + clamp(-rel.y / max(uBox.w, 1.0) * 0.25 + 0.2, 0.0, 0.6));
  float alpha = clamp((rim + halo) * mask * uOpacity, 0.0, 0.72);
  if (alpha <= 0.002) discard;
  gl_FragColor = vec4(col, alpha);
}
`

function createSparkTexture(): CanvasTexture {
  const c = document.createElement('canvas')
  c.width = 32
  c.height = 32
  const ctx = c.getContext('2d')
  if (ctx) {
    const grad = ctx.createRadialGradient(16, 16, 0, 16, 16, 16)
    grad.addColorStop(0, 'rgba(255, 255, 255, 1)')
    grad.addColorStop(0.35, 'rgba(255, 232, 185, 0.85)')
    grad.addColorStop(1, 'rgba(255, 160, 110, 0)')
    ctx.fillStyle = grad
    ctx.fillRect(0, 0, 32, 32)
  }
  const tex = new CanvasTexture(c)
  tex.colorSpace = SRGBColorSpace
  return tex
}

const SPARK_COUNT = 28

export function createTooltipAuraScene(canvas: HTMLCanvasElement): TooltipAuraSceneHandle {
  const renderer = new WebGLRenderer({
    canvas,
    alpha: true,
    antialias: true,
    powerPreference: 'low-power',
  })
  renderer.setClearColor(0x000000, 0)

  const scene = new Scene()
  const camera = new OrthographicCamera(-1, 1, 1, -1, 0, 10)
  camera.position.z = 1

  const uResolution = new Vector2(window.innerWidth || 1, window.innerHeight || 1)
  const uBox = new Vector4(0, 0, 80, 28)
  const uPrimary = new Color('#c15f3c')
  const uSecondary = new Color('#f09d51')

  const haloGeo = new PlaneGeometry(2, 2)
  const haloMat = new ShaderMaterial({
    vertexShader: HALO_VERT,
    fragmentShader: HALO_FRAG,
    transparent: true,
    depthWrite: false,
    blending: AdditiveBlending,
    uniforms: {
      uResolution: { value: uResolution },
      uBox: { value: uBox },
      uTime: { value: 0 },
      uOpacity: { value: 0 },
      uPrimary: { value: uPrimary },
      uSecondary: { value: uSecondary },
    },
  })
  const haloMesh = new Mesh(haloGeo, haloMat)
  haloMesh.frustumCulled = false
  scene.add(haloMesh)

  const sparkPositions = new Float32Array(SPARK_COUNT * 3)
  const sparkSeeds = new Float32Array(SPARK_COUNT * 3)
  for (let i = 0; i < SPARK_COUNT; i++) {
    sparkSeeds[i * 3] = Math.random() * 2 - 1 // horizontal slot [-1, 1]
    sparkSeeds[i * 3 + 1] = Math.random() // lifecycle phase [0, 1)
    sparkSeeds[i * 3 + 2] = 0.55 + Math.random() * 0.85 // speed factor
  }
  const sparkGeo = new BufferGeometry()
  sparkGeo.setAttribute('position', new BufferAttribute(sparkPositions, 3))
  const sparkTex = createSparkTexture()
  const sparkMat = new PointsMaterial({
    map: sparkTex,
    color: uSecondary,
    size: 5.5,
    sizeAttenuation: false,
    transparent: true,
    opacity: 0,
    depthWrite: false,
    blending: AdditiveBlending,
  })
  const sparks = new Points(sparkGeo, sparkMat)
  sparks.frustumCulled = false
  scene.add(sparks)

  let viewW = window.innerWidth || 1
  let viewH = window.innerHeight || 1
  let reducedMotion = false
  let rafId = 0
  let disposed = false
  let lastFrame = 0
  let currentOpacity = 0

  let target: TooltipAuraTarget = {
    active: false,
    x: 0,
    y: 0,
    width: 160,
    height: 52,
    tone: 'accent',
    theme: 'light',
  }

  const syncTargetBox = () => {
    const cx = target.x + target.width / 2
    const cy = target.y + target.height / 2
    uBox.set(cx, cy, Math.max(24, target.width / 2), Math.max(16, target.height / 2))
  }

  const updateSparks = (dt: number, elapsed: number) => {
    const cx = uBox.x
    const cy = uBox.y
    const hw = uBox.z + 10
    const hh = uBox.w + 8
    const pos = sparkGeo.getAttribute('position') as BufferAttribute

    for (let i = 0; i < SPARK_COUNT; i++) {
      const idx = i * 3
      let life = sparkSeeds[idx + 1] + dt * 0.42 * sparkSeeds[idx + 2]
      if (life >= 1) {
        life -= 1
        sparkSeeds[idx] = Math.random() * 2 - 1
      }
      sparkSeeds[idx + 1] = life

      const slot = sparkSeeds[idx]
      const px = cx + slot * hw + Math.sin(elapsed * 2.2 + i * 1.7) * 6
      const py = cy + hh * (1 - life * 2.15) - life * 16
      const ndcX = (px / Math.max(viewW, 1)) * 2 - 1
      const ndcY = 1 - (py / Math.max(viewH, 1)) * 2
      pos.setXYZ(i, ndcX, ndcY, 0)
    }
    pos.needsUpdate = true
  }

  const stopLoop = () => {
    if (rafId) {
      cancelAnimationFrame(rafId)
      rafId = 0
    }
  }

  const renderOnce = () => {
    renderer.render(scene, camera)
  }

  const tick = (now: number) => {
    if (disposed) return
    const dt = lastFrame ? Math.min(0.05, (now - lastFrame) / 1000) : 0.016
    lastFrame = now

    const goal = target.active ? (reducedMotion ? 0.65 : 1) : 0
    const rate = target.active ? 14 : 9
    currentOpacity += (goal - currentOpacity) * Math.min(1, dt * rate)

    haloMat.uniforms.uTime.value = now / 1000
    haloMat.uniforms.uOpacity.value = currentOpacity
    sparkMat.opacity = reducedMotion ? 0 : currentOpacity * 0.72

    if (!reducedMotion) {
      updateSparks(dt, now / 1000)
    }

    renderOnce()

    if (!target.active && currentOpacity < 0.005) {
      currentOpacity = 0
      haloMat.uniforms.uOpacity.value = 0
      sparkMat.opacity = 0
      renderOnce()
      rafId = 0
      lastFrame = 0
      return
    }
    rafId = requestAnimationFrame(tick)
  }

  const ensureLoop = () => {
    if (disposed || rafId) return
    lastFrame = 0
    rafId = requestAnimationFrame(tick)
  }

  const resize = (width: number, height: number, dpr: number) => {
    viewW = Math.max(1, width)
    viewH = Math.max(1, height)
    renderer.setPixelRatio(Math.min(dpr || 1, 2))
    renderer.setSize(viewW, viewH, false)
    uResolution.set(viewW, viewH)
    if (currentOpacity > 0) renderOnce()
  }

  resize(window.innerWidth, window.innerHeight, window.devicePixelRatio || 1)

  return {
    setTarget: (next) => {
      target = next
      const palette = resolveAuraColors(next.theme, next.tone)
      uPrimary.set(palette.primary)
      uSecondary.set(palette.secondary)
      sparkMat.color.copy(uSecondary)
      syncTargetBox()
      if (next.active || currentOpacity > 0) ensureLoop()
    },
    setReducedMotion: (reduced) => {
      reducedMotion = reduced
      if (currentOpacity > 0) ensureLoop()
    },
    resize,
    dispose: () => {
      disposed = true
      stopLoop()
      haloGeo.dispose()
      haloMat.dispose()
      sparkGeo.dispose()
      sparkMat.dispose()
      sparkTex.dispose()
      renderer.dispose()
    },
  }
}
```

- [ ] **Step 2: Create `frontend/src/components/TooltipAuraCanvas.tsx`**

```tsx
import { useEffect, useRef } from 'react'
import { createTooltipAuraScene } from './tooltipAuraScene'
import type { TooltipAuraSceneHandle, TooltipAuraTarget } from './tooltipAuraScene'

export function TooltipAuraCanvas({
  target,
  onUnsupported,
}: {
  target: TooltipAuraTarget
  onUnsupported?: () => void
}) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const sceneRef = useRef<TooltipAuraSceneHandle | null>(null)
  const unsupportedRef = useRef(onUnsupported)
  unsupportedRef.current = onUnsupported

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    const media = window.matchMedia('(prefers-reduced-motion: reduce)')
    try {
      const handle = createTooltipAuraScene(canvas)
      handle.setReducedMotion(media.matches)
      sceneRef.current = handle

      const onResize = () => handle.resize(window.innerWidth, window.innerHeight, window.devicePixelRatio || 1)
      const onMotion = () => handle.setReducedMotion(media.matches)

      window.addEventListener('resize', onResize)
      media.addEventListener('change', onMotion)

      return () => {
        window.removeEventListener('resize', onResize)
        media.removeEventListener('change', onMotion)
        handle.dispose()
        sceneRef.current = null
      }
    } catch {
      unsupportedRef.current?.()
      return undefined
    }
  }, [])

  useEffect(() => {
    sceneRef.current?.setTarget(target)
  }, [target])

  return <canvas ref={canvasRef} aria-hidden className="pointer-events-none fixed inset-0 h-full w-full" />
}

export default TooltipAuraCanvas
```

- [ ] **Step 3: Verify lint and Vite build emit a separate Three.js chunk**

Run from `frontend/`:

```powershell
npm run lint; npm run build
```

Expected: `oxlint` passes with 0 errors and `vite build` succeeds cleanly.

- [ ] **Step 4: Commit Task 2**

```powershell
git add frontend/src/components/tooltipAuraScene.ts frontend/src/components/TooltipAuraCanvas.tsx; git commit -m "feat(frontend): add lazy Three.js shader aura canvas for featured tooltips"
```

---

### Task 3: Root `<TooltipProvider>`, `<Tip>`, Top-Layer `<TooltipViewport>`, and `ui.tsx` Integration

**Files:**
- Create: `frontend/src/components/Tooltip.tsx`
- Modify: `frontend/src/components/ui.tsx:1-173`
- Modify: `frontend/src/main.tsx:1-30`

**Interfaces:**
- Consumes from `frontend/src/lib/tooltipModel.ts`: `CLOSE_DELAY_MS`, `TipProp`, `TipSpec`, `TooltipPlacementResult`, `TooltipRect`, `computeTooltipPosition`, `getOpenDelayMs`, `normalizeTip`
- Consumes from `frontend/src/lib/theme.ts`: `useTheme`
- Consumes dynamically: `./TooltipAuraCanvas` (via `React.lazy`)
- Produces from `frontend/src/components/Tooltip.tsx`:
  - `TooltipProvider({ children }: { children: ReactNode })`
  - `Tip({ tip, disabled, className, block, children }: { tip?: TipProp; disabled?: boolean; className?: string; block?: boolean; children: ReactElement<Record<string, unknown>> })`
- Produces from `frontend/src/components/ui.tsx`:
  - Extended `Button` (`tip?: TipProp; disabledReason?: string`)
  - Extended `Toggle` (`tip?: TipProp`)
  - Extended `Select` (`tip?: TipProp`)
  - Upgraded `OriginalityMeter` (uses `<Tip>` instead of native `title`)

- [ ] **Step 1: Create `frontend/src/components/Tooltip.tsx`**

Implement `<TooltipProvider>`, `<Tip>`, and Top-Layer `<TooltipViewport>`:
- Uses `createContext` inside `Tooltip.tsx` (non-exported internal context) for `openTip` / `scheduleOpen` / `scheduleClose` / `dismissNow` / `activeId`.
- Tracks `active: { id: string; spec: TipSpec; anchorEl: HTMLElement } | null`.
- On `scheduleOpen(id, spec, anchorEl, source)`:
  - Ignores `pointerType === 'touch'`.
  - Clears pending close/open timers.
  - Uses `getOpenDelayMs(source, Boolean(active), lastClosedAt, Date.now())` to open immediately during warm scrub or after `280ms`/`80ms`.
- Measures rendered tooltip box via `useLayoutEffect` + `ResizeObserver` on the card element and computes `{ side, x, y, caretOffsetPx }` with `computeTooltipPosition(...)`.
- Dismisses immediately on `pointerdown`, `Escape` key, `scroll` (`capture: true`), or `popstate`.
- Uses `popover="manual"` on the portal host `<div ref={popoverRef} popover="manual" ...>`: whenever `active` opens, calls `hidePopover()` (if already open and an open `<dialog open>` exists) then `showPopover()` inside `try / catch`, ensuring the tooltip stacks **above** open `<dialog>.showModal()` modals in the browser Top Layer, while keeping `pointer-events-none` and fixed `z-[70]` fallback.
- Lazy-loads `TooltipAuraCanvas` (`const LazyAuraCanvas = lazy(() => import('./TooltipAuraCanvas'))`) only once `active?.spec.effect === 'ai' || active?.spec.effect === 'hero'` has been seen (and keeps it mounted thereafter with `active: false` when closed so its WebGL loop pauses at 0% idle cost). Falls back cleanly to a subtle CSS radial aura if WebGL fails or `prefers-reduced-motion: reduce` is active.
- `<Tip>`:
  - If `!normalized`: renders `children` untouched.
  - If `disabled` or child is not a single DOM-friendly element: renders `<span className={clsx(block ? 'block w-full' : 'inline-flex', className)} ...>{children}</span>` with pointer + focus handlers and `aria-describedby` when open.
  - Otherwise uses `cloneElement(children, mergedProps)` chaining any existing `onPointerEnter`, `onPointerLeave`, `onPointerDown`, `onFocus`, `onBlur`, `aria-describedby` on the child element without adding extra wrapper DOM nodes!

Write `frontend/src/components/Tooltip.tsx`:

```tsx
import { clsx } from 'clsx'
import { Sparkles } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import {
  Suspense,
  cloneElement,
  createContext,
  isValidElement,
  lazy,
  useCallback,
  useContext,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import type { FocusEvent, PointerEvent, ReactElement, ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { useTheme } from '../lib/theme'
import {
  CLOSE_DELAY_MS,
  computeTooltipPosition,
  getOpenDelayMs,
  normalizeTip,
} from '../lib/tooltipModel'
import type { TipProp, TipSpec, TooltipPlacementResult } from '../lib/tooltipModel'

const LazyAuraCanvas = lazy(() => import('./TooltipAuraCanvas'))

interface ActiveTooltip {
  id: string
  spec: TipSpec
  anchorEl: HTMLElement
}

interface TooltipApi {
  activeId: string | null
  openWithDelay: (id: string, spec: TipSpec, anchorEl: HTMLElement, source: 'pointer' | 'focus') => void
  scheduleClose: (id: string) => void
  dismissNow: () => void
}

const TooltipContext = createContext<TooltipApi | null>(null)

export function TooltipProvider({ children }: { children: ReactNode }) {
  const [active, setActive] = useState<ActiveTooltip | null>(null)
  const activeRef = useRef<ActiveTooltip | null>(null)
  activeRef.current = active

  const openTimer = useRef<number | null>(null)
  const closeTimer = useRef<number | null>(null)
  const lastClosedAt = useRef(0)

  const clearTimers = useCallback(() => {
    if (openTimer.current !== null) {
      window.clearTimeout(openTimer.current)
      openTimer.current = null
    }
    if (closeTimer.current !== null) {
      window.clearTimeout(closeTimer.current)
      closeTimer.current = null
    }
  }, [])

  const dismissNow = useCallback(() => {
    clearTimers()
    if (activeRef.current) lastClosedAt.current = Date.now()
    setActive(null)
  }, [clearTimers])

  const openWithDelay = useCallback(
    (id: string, spec: TipSpec, anchorEl: HTMLElement, source: 'pointer' | 'focus') => {
      clearTimers()
      const delay = getOpenDelayMs(source, Boolean(activeRef.current), lastClosedAt.current, Date.now())
      if (delay === 0) {
        setActive({ id, spec, anchorEl })
        return
      }
      openTimer.current = window.setTimeout(() => {
        openTimer.current = null
        if (anchorEl.isConnected) setActive({ id, spec, anchorEl })
      }, delay)
    },
    [clearTimers],
  )

  const scheduleClose = useCallback(
    (id: string) => {
      if (openTimer.current !== null) {
        window.clearTimeout(openTimer.current)
        openTimer.current = null
      }
      if (closeTimer.current !== null) window.clearTimeout(closeTimer.current)
      closeTimer.current = window.setTimeout(() => {
        closeTimer.current = null
        setActive((cur) => {
          if (cur && cur.id === id) {
            lastClosedAt.current = Date.now()
            return null
          }
          return cur
        })
      }, CLOSE_DELAY_MS)
    },
    [],
  )

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') dismissNow()
    }
    const onScroll = () => {
      if (activeRef.current) dismissNow()
    }
    const onBlur = () => dismissNow()
    window.addEventListener('keydown', onKey)
    window.addEventListener('scroll', onScroll, true)
    window.addEventListener('blur', onBlur)
    window.addEventListener('popstate', onBlur)
    return () => {
      clearTimers()
      window.removeEventListener('keydown', onKey)
      window.removeEventListener('scroll', onScroll, true)
      window.removeEventListener('blur', onBlur)
      window.removeEventListener('popstate', onBlur)
    }
  }, [clearTimers, dismissNow])

  const api = useMemo<TooltipApi>(
    () => ({
      activeId: active?.id ?? null,
      openWithDelay,
      scheduleClose,
      dismissNow,
    }),
    [active?.id, dismissNow, openWithDelay, scheduleClose],
  )

  return (
    <TooltipContext.Provider value={api}>
      {children}
      <TooltipViewport active={active} onAnchorDetached={dismissNow} />
    </TooltipContext.Provider>
  )
}

type ChildProps = {
  onPointerEnter?: (e: PointerEvent<HTMLElement>) => void
  onPointerLeave?: (e: PointerEvent<HTMLElement>) => void
  onPointerDown?: (e: PointerEvent<HTMLElement>) => void
  onFocus?: (e: FocusEvent<HTMLElement>) => void
  onBlur?: (e: FocusEvent<HTMLElement>) => void
  'aria-describedby'?: string
}

export function Tip({
  tip,
  disabled = false,
  className,
  block = false,
  children,
}: {
  tip?: TipProp
  disabled?: boolean
  className?: string
  block?: boolean
  children: ReactElement<ChildProps>
}) {
  const ctx = useContext(TooltipContext)
  const id = useId()
  const spec = useMemo(() => normalizeTip(tip, disabled), [tip, disabled])
  const lastPointer = useRef<'mouse' | 'pen' | 'touch' | ''>('')

  if (!spec || !ctx) return children

  const isOpen = ctx.activeId === id
  const { openWithDelay, scheduleClose, dismissNow } = ctx

  const onEnter = (e: PointerEvent<HTMLElement>) => {
    lastPointer.current = (e.pointerType as 'mouse' | 'pen' | 'touch') || 'mouse'
    if (e.pointerType === 'touch') return
    openWithDelay(id, spec, e.currentTarget, 'pointer')
  }

  const onLeave = (e: PointerEvent<HTMLElement>) => {
    if (e.pointerType === 'touch') return
    scheduleClose(id)
  }

  const onDown = () => {
    dismissNow()
  }

  const onFocus = (e: FocusEvent<HTMLElement>) => {
    if (lastPointer.current === 'touch') return
    if (e.currentTarget.matches(':focus-visible') || disabled) {
      openWithDelay(id, spec, e.currentTarget, 'focus')
    }
  }

  const onBlur = () => {
    scheduleClose(id)
  }

  if (disabled) {
    return (
      <span
        tabIndex={0}
        aria-describedby={isOpen ? id : undefined}
        onPointerEnter={onEnter}
        onPointerLeave={onLeave}
        onPointerDown={onDown}
        onFocus={onFocus}
        onBlur={onBlur}
        className={clsx(block ? 'block w-full' : 'inline-flex', 'cursor-not-allowed', className)}
      >
        {children}
      </span>
    )
  }

  if (!isValidElement<ChildProps>(children)) return children

  const prev = children.props
  return cloneElement(children, {
    'aria-describedby': [prev['aria-describedby'], isOpen ? id : undefined].filter(Boolean).join(' ') || undefined,
    onPointerEnter: (e: PointerEvent<HTMLElement>) => {
      prev.onPointerEnter?.(e)
      onEnter(e)
    },
    onPointerLeave: (e: PointerEvent<HTMLElement>) => {
      prev.onPointerLeave?.(e)
      onLeave(e)
    },
    onPointerDown: (e: PointerEvent<HTMLElement>) => {
      prev.onPointerDown?.(e)
      onDown()
    },
    onFocus: (e: FocusEvent<HTMLElement>) => {
      prev.onFocus?.(e)
      onFocus(e)
    },
    onBlur: (e: FocusEvent<HTMLElement>) => {
      prev.onBlur?.(e)
      onBlur()
    },
  })
}

function TooltipViewport({
  active,
  onAnchorDetached,
}: {
  active: ActiveTooltip | null
  onAnchorDetached: () => void
}) {
  const { resolved } = useTheme()
  const hostRef = useRef<HTMLDivElement | null>(null)
  const cardRef = useRef<HTMLDivElement | null>(null)
  const [pos, setPos] = useState<TooltipPlacementResult>({ side: 'top', x: -9999, y: -9999, caretOffsetPx: 24 })
  const [auraMounted, setAuraMounted] = useState(false)
  const [webglUnsupported, setWebglUnsupported] = useState(false)
  const [reducedMotion, setReducedMotion] = useState(() =>
    typeof window !== 'undefined' ? window.matchMedia('(prefers-reduced-motion: reduce)').matches : false,
  )

  const isFeatured = Boolean(active && (active.spec.effect === 'ai' || active.spec.effect === 'hero'))

  useEffect(() => {
    if (isFeatured) setAuraMounted(true)
  }, [isFeatured])

  useEffect(() => {
    const media = window.matchMedia('(prefers-reduced-motion: reduce)')
    const onChange = () => setReducedMotion(media.matches)
    media.addEventListener('change', onChange)
    return () => media.removeEventListener('change', onChange)
  }, [])

  // Keep the portal in the Top Layer above any active <dialog>.showModal().
  useLayoutEffect(() => {
    const el = hostRef.current as (HTMLDivElement & { showPopover?: () => void; hidePopover?: () => void }) | null
    if (!el || typeof el.showPopover !== 'function') return
    if (active) {
      try {
        if (el.matches(':popover-open')) el.hidePopover?.()
        el.showPopover()
      } catch {
        /* fallback to fixed z-index */
      }
    } else {
      const t = window.setTimeout(() => {
        try {
          if (el.matches(':popover-open')) el.hidePopover?.()
        } catch {
          /* ignore */
        }
      }, 240)
      return () => window.clearTimeout(t)
    }
    return undefined
  }, [active])

  const measure = useCallback(() => {
    if (!active || !cardRef.current) return
    if (!active.anchorEl.isConnected) {
      onAnchorDetached()
      return
    }
    const rect = active.anchorEl.getBoundingClientRect()
    const cardRect = cardRef.current.getBoundingClientRect()
    if (cardRect.width === 0 || cardRect.height === 0) return
    setPos(
      computeTooltipPosition(
        { left: rect.left, top: rect.top, width: rect.width, height: rect.height },
        { width: cardRect.width, height: cardRect.height },
        { width: window.innerWidth, height: window.innerHeight },
        active.spec.side,
      ),
    )
  }, [active, onAnchorDetached])

  useLayoutEffect(() => {
    if (!active) return
    measure()
    const card = cardRef.current
    if (!card || typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(measure)
    ro.observe(card)
    window.addEventListener('resize', measure)
    return () => {
      ro.disconnect()
      window.removeEventListener('resize', measure)
    }
  }, [active, measure])

  const cardWidth = cardRef.current?.offsetWidth ?? 200
  const cardHeight = cardRef.current?.offsetHeight ?? 52

  const auraTarget = useMemo(
    () => ({
      active: Boolean(isFeatured && pos.x > -9000),
      x: pos.x,
      y: pos.y,
      width: cardWidth,
      height: cardHeight,
      tone: active?.spec.tone ?? 'accent',
      theme: resolved,
    }),
    [active?.spec.tone, cardHeight, cardWidth, isFeatured, pos.x, pos.y, resolved],
  )

  const slideOffset =
    reducedMotion
      ? { x: 0, y: 0 }
      : pos.side === 'top'
        ? { x: 0, y: 4 }
        : pos.side === 'bottom'
          ? { x: 0, y: -4 }
          : pos.side === 'left'
            ? { x: 4, y: 0 }
            : { x: -4, y: 0 }

  if (typeof document === 'undefined') return null

  return createPortal(
    <div
      ref={hostRef}
      popover="manual"
      className="pointer-events-none fixed inset-0 z-[70] m-0 h-full w-full overflow-visible border-0 bg-transparent p-0"
    >
      {auraMounted && !reducedMotion && !webglUnsupported && (
        <Suspense fallback={null}>
          <LazyAuraCanvas target={auraTarget} onUnsupported={() => setWebglUnsupported(true)} />
        </Suspense>
      )}
      <AnimatePresence>
        {active && (
          <motion.div
            key="editorial-tooltip"
            ref={cardRef}
            id={active.id}
            role="tooltip"
            initial={{ opacity: 0, scale: reducedMotion ? 1 : 0.96, x: slideOffset.x, y: slideOffset.y }}
            animate={{ opacity: 1, scale: 1, x: 0, y: 0 }}
            exit={{ opacity: 0, scale: reducedMotion ? 1 : 0.97 }}
            transition={{ duration: reducedMotion ? 0.08 : 0.14, ease: [0.2, 0.7, 0.2, 1] }}
            style={{ left: pos.x, top: pos.y }}
            className={clsx(
              'fixed max-w-[280px] rounded-xl border border-line bg-panel/95 px-3 py-2 text-left text-ink shadow-[0_14px_34px_-12px_rgba(0,0,0,0.34)] backdrop-blur-md',
              isFeatured && (reducedMotion || webglUnsupported) && (
                active.spec.tone === 'info'
                  ? 'ring-1 ring-info/45 shadow-[0_0_24px_-6px_var(--c-info)]'
                  : 'ring-1 ring-accent/45 shadow-[0_0_24px_-6px_var(--c-accent)]'
              ),
            )}
          >
            {isFeatured && (
              <span
                aria-hidden
                className="absolute inset-x-3 top-0 h-[2px] rounded-full opacity-90"
                style={{
                  background:
                    active.spec.tone === 'info'
                      ? 'linear-gradient(90deg, transparent, var(--c-info), transparent)'
                      : 'linear-gradient(90deg, transparent, var(--c-accent), transparent)',
                }}
              />
            )}

            <div className="flex items-center gap-2">
              {active.spec.effect === 'ai' && (
                <Sparkles className={clsx('size-3 shrink-0', active.spec.tone === 'info' ? 'text-info' : 'text-accent')} />
              )}
              {active.spec.effect === 'hero' && (
                <span className={clsx('size-1.5 shrink-0 rounded-full', active.spec.tone === 'info' ? 'bg-info' : 'bg-accent')} />
              )}
              <span className="text-[12.5px] font-medium leading-snug text-ink">{active.spec.title}</span>
              {active.spec.shortcut && (
                <kbd className="ml-auto shrink-0 rounded border border-line bg-panel-2 px-1.5 py-0.5 font-mono text-[10px] text-muted">
                  {active.spec.shortcut}
                </kbd>
              )}
            </div>

            {active.spec.description && (
              <p className="mt-0.5 text-[12px] leading-snug text-muted">{active.spec.description}</p>
            )}

            {active.spec.disabledReason && (
              <p className="mt-1 border-t border-line-soft pt-1 text-[11px] font-medium leading-snug text-accent">
                {active.spec.disabledReason}
              </p>
            )}

            <Caret side={pos.side} offsetPx={pos.caretOffsetPx} />
          </motion.div>
        )}
      </AnimatePresence>
    </div>,
    document.body,
  )
}

function Caret({ side, offsetPx }: { side: TooltipPlacementResult['side']; offsetPx: number }) {
  const style =
    side === 'top'
      ? { left: offsetPx - 4, bottom: -5 }
      : side === 'bottom'
        ? { left: offsetPx - 4, top: -5 }
        : side === 'left'
          ? { top: offsetPx - 4, right: -5 }
          : { top: offsetPx - 4, left: -5 }

  return (
    <span
      aria-hidden
      style={style}
      className={clsx(
        'absolute size-2 rotate-45 bg-panel',
        side === 'top' && 'border-b border-r border-line',
        side === 'bottom' && 'border-l border-t border-line',
        side === 'left' && 'border-r border-t border-line',
        side === 'right' && 'border-b border-l border-line',
      )}
    />
  )
}
```

- [ ] **Step 2: Extend `frontend/src/components/ui.tsx` with `tip` / `disabledReason` props and upgrade `OriginalityMeter`**

Modify `frontend/src/components/ui.tsx`:
- Import `Tip` from `'./Tooltip'` and `type { TipProp }` from `'../lib/tooltipModel'`.
- On `Button`: add `tip?: TipProp` and `disabledReason?: string`. When `tip` is set, wrap the `<button>` with `<Tip tip={tip} disabled={disabled || loading} ...>` (passing `block` if `className?.includes('w-full')` so full-width buttons preserve layout!). If `disabledReason` is provided and `tip` is a string or object, merge it into `{ ...(typeof tip === 'string' ? { title: tip } : tip), disabledReason }`.
- On `Select`: add optional `tip?: TipProp` wrapping `<select>` with `<Tip tip={tip} disabled={props.disabled} block>` when `tip` is present.
- On `Toggle`: add optional `tip?: TipProp` wrapping `<button>` with `<Tip tip={tip}>`.
- On `OriginalityMeter`: replace `title={`${v}% original wording`}` on the outer `<span>` with `<Tip tip={{ title: `${v}% original wording`, description: "Share of phrasing written fresh by AI rather than matching source passages." }}>`!

- [ ] **Step 3: Wrap root app in `<TooltipProvider>` in `frontend/src/main.tsx`**

Edit `frontend/src/main.tsx` around lines 9-29 to wrap `<ConfirmProvider>` and `<App />` inside `<TooltipProvider>`:

```tsx
import { TooltipProvider } from './components/Tooltip'
// ...
    <ThemeProvider>
      <QueryClientProvider client={queryClient}>
        <BrowserRouter>
          <TooltipProvider>
            <ConfirmProvider>
              <App />
            </ConfirmProvider>
          </TooltipProvider>
          <ThemedToaster />
        </BrowserRouter>
      </QueryClientProvider>
    </ThemeProvider>
```

- [ ] **Step 4: Run tests, lint, and build**

Run from `frontend/`:

```powershell
npm test; npm run lint; npm run build
```

Expected: All unit tests pass, `oxlint` 0 errors, `tsc -b && vite build` succeeds.

- [ ] **Step 5: Commit Task 3**

```powershell
git add frontend/src/components/Tooltip.tsx frontend/src/components/ui.tsx frontend/src/main.tsx; git commit -m "feat(frontend): wire TooltipProvider, Top-Layer Tip component, and ui.tsx integration"
```

---

### Task 4: App Shell, Navigation, Auth & Wakeup Controls

**Files:**
- Modify: `frontend/src/components/Layout.tsx:14-124`
- Modify: `frontend/src/components/ThemeToggle.tsx:1-34`
- Modify: `frontend/src/components/RunButton.tsx:1-35`
- Modify: `frontend/src/components/DraftJobs.tsx:60-178`
- Modify: `frontend/src/pages/Login.tsx:54-63`
- Modify: `frontend/src/components/ErrorBoundary.tsx:41-56`
- Modify: `frontend/src/components/ConfirmDialog.tsx:63-81`
- Modify: `frontend/src/components/wakeup/WakeupHyperdrive.tsx:119-168`

**Interfaces:**
- Consumes: `Tip` from `./Tooltip` (`../components/Tooltip`), `Button` `tip`/`disabledReason` from `./ui`

- [ ] **Step 1: Add navigation & shell tooltips in `Layout.tsx`, `ThemeToggle.tsx`, `RunButton.tsx`, `DraftJobs.tsx`**

Apply these exact upgrades:
- **`Layout.tsx`:**
  - Add `tip` copy on every item in `NAV`:
    - `Dashboard`: *"Editorial overview, pipeline status, and intake metrics"* (`side: 'right'`)
    - `Review queue`: *"AI-written drafts waiting for editorial approval"* (plus dynamic status suffix if `writing > 0` or `drafts > 0`, e.g., `${drafts} waiting review, ${writing} writing now`)
    - `Stories`: *"Multi-outlet story clusters and cross-source composition"*
    - `From transcript`: *"Turn meeting transcripts and photos into a news draft"*
    - `Sources`: *"Manage followed feeds and scan public US news wires"*
    - `Potomac24 news`: *"Scan the Potomac24 organization watchlist and capabilities"*
    - `Settings`: *"Edit versioned AI prompts and inspect API connections"*
  - Replace `<span title={`${writing} being written`}>` and `<span title={`${drafts} waiting for review`}>` with clean `<Tip>` wrappers (or remove redundant native `title` so hovering the nav row shows the unified rich tooltip without colliding).
  - Wrap `Sign out` buttons (sidebar + mobile drawer) in `<Tip tip={{ title: 'Sign out', description: 'Lock the editor desk and return to login.' }}>`.
  - Wrap mobile `Open menu` and `Close menu` buttons in `<Tip>`.
  - Wrap header `Search` button (`onClick={() => setPalette(true)}`) in `<Tip tip={{ title: 'Command menu', description: 'Search drafts, filter by topic, jump to any page, or trigger a run.', shortcut: 'Ctrl K', effect: 'hero', tone: 'info' }}>`.
- **`ThemeToggle.tsx`:**
  - Replace `title={o.label}` with `<Tip tip={{ title: o.label, description: o.mode === 'light' ? 'Warm ivory paper palette.' : o.mode === 'dark' ? 'Warm charcoal editorial palette.' : 'Follow your OS light or dark setting.' }}>`.
- **`RunButton.tsx`:**
  - Replace `title={running ? ... : RUN_EXPLAINER}` with `tip={{ title: 'Collect new articles now', description: RUN_EXPLAINER, effect: 'hero' }}` and `disabledReason={running ? 'A collection run is already in progress.' : undefined}`.
- **`DraftJobs.tsx`:**
  - `WritingPill`: replace native `title` on `<Link>` with `<Tip tip={{ title: `Writing ${plural(active, 'story', 'stories')}`, description: 'AI is reading and drafting in the background. Click to inspect progress.', effect: 'ai', tone: 'info' }}>`.
  - `DraftJobsPanel` `Clear finished` button: replace native `title` with `tip={{ title: 'Clear finished jobs', description: 'Hide finished and failed jobs from this list. The drafts themselves are kept.' }}`.
  - `JobRow`: add `tip` on `Review draft` link (`<Tip tip={{ title: 'Review draft', description: 'Open the finished draft to edit, verify checks, and publish.' }}>`), `Try again` button (`tip={{ title: 'Retry writing', description: 'Re-run background story generation for these picks.', effect: 'ai' }}`), and `Dismiss` (`X`) button (`tip={{ title: 'Remove from list', description: 'Dismiss this job entry from the panel.' }}`).

- [ ] **Step 2: Add tooltips to `Login.tsx`, `ErrorBoundary.tsx`, `ConfirmDialog.tsx`, and `WakeupHyperdrive.tsx`**

- **`Login.tsx`:** Add `tip={{ title: 'Sign in', description: 'Open the NewsAI editorial desk.' }}` on the submit `<Button>`.
- **`ErrorBoundary.tsx`:** Wrap `Try again` (`"Reset this page without reloading the app."`) and `Reload app` (`"Refresh the browser to load the latest app build."`) in `<Tip>`.
- **`ConfirmDialog.tsx`:** Add `tip` on `Cancel` (`"Dismiss without making changes."`, `shortcut: 'Esc'`), `alternative` button (`"Take the alternative action instead."`), and confirm button (`danger ? 'Proceed with this destructive action.' : 'Confirm and apply this action.'`).
- **`WakeupHyperdrive.tsx`:** Wrap `Skip preview` (`"Exit preview mode and enter the app as soon as the API responds."`) and `Retry now` (`effect: 'hero'`, `"Ping the API health endpoint immediately instead of waiting for the next poll."`) in `<Tip>`.

- [ ] **Step 3: Run lint & build**

Run from `frontend/`:

```powershell
npm run lint; npm run build
```

Expected: 0 lint errors, clean TypeScript & Vite build.

- [ ] **Step 4: Commit Task 4**

```powershell
git add frontend/src/components/Layout.tsx frontend/src/components/ThemeToggle.tsx frontend/src/components/RunButton.tsx frontend/src/components/DraftJobs.tsx frontend/src/pages/Login.tsx frontend/src/components/ErrorBoundary.tsx frontend/src/components/ConfirmDialog.tsx frontend/src/components/wakeup/WakeupHyperdrive.tsx; git commit -m "feat(frontend): add editorial tooltips to shell, navigation, auth, and wakeup"
```

---

### Task 5: Core Editorial Pages (`Dashboard`, `Queue`, `Review`, `Settings`)

**Files:**
- Modify: `frontend/src/pages/Dashboard.tsx:57-290`
- Modify: `frontend/src/pages/Queue.tsx:80-220`
- Modify: `frontend/src/pages/Review.tsx:176-970`
- Modify: `frontend/src/pages/Settings.tsx:37-177`

**Interfaces:**
- Consumes: `Tip` from `../components/Tooltip`, `Button` / `Select` `tip` & `disabledReason` from `../components/ui`

- [ ] **Step 1: Add tooltips in `Dashboard.tsx` and `Queue.tsx`**

- **`Dashboard.tsx`:**
  - `Start reviewing` `<Link to="/queue">`: wrap in `<Tip tip={{ title: 'Open review queue', description: 'Inspect, edit, and approve waiting AI drafts.' }}>`.
  - `RunIssues` toggle button: wrap in `<Tip tip={{ title: open ? 'Hide run issues' : 'Show run issues', description: 'Inspect fetch, extraction, or writing errors from this run.' }}>`.
  - `SourcesHealth` `Manage` `<Link to="/sources">`: wrap in `<Tip tip={{ title: 'Manage sources', description: 'Configure followed feeds, check errors, or pause outlets.' }}>`.
- **`Queue.tsx`:**
  - Status `TABS` buttons: wrap each in `<Tip tip={{ title: `${t.label} drafts`, description: /* clear description per tab status */ }}>`.
  - Search clear `X` button: wrap in `<Tip tip={{ title: 'Clear search', description: 'Reset the headline search filter.', shortcut: 'Esc' }}>`.
  - `TopicChip` button: wrap in `<Tip tip={{ title: label === 'All topics' ? 'Show all topics' : `Filter by ${label}`, description: count ? `${count} matching items in this view.` : 'No drafts in this topic for the current filter.' }}>`.
  - Pagination `Previous` / `Next` buttons: add `tip` + `disabledReason`.
  - `Empty` `Show all topics` button: add `tip`.
  - `DraftCard` source ink dots: replace `title={n}` with `<Tip tip={{ title: n, description: 'Contributing source outlet.' }}>`.

- [ ] **Step 2: Add tooltips & upgrade all native `title=` attributes in `Review.tsx`**

- Back link `Review queue`: `<Tip tip={{ title: 'Back to queue', description: 'Return to the drafts list.' }}>`.
- `TopicPicker`: remove `title="Change topic"`, wrap `<label>` in `<Tip tip={{ title: 'Change topic', description: 'Reassign this article to a different news beat.' }}>`.
- `Edit text`, `Cancel`, `Save changes`: add `tip` props; on `Save changes`, replace `title={!draft.headline.trim() || !draft.body_md.trim() ? ... : undefined}` with `disabledReason={!draft.headline.trim() || !draft.body_md.trim() ? 'Headline and body are required' : !dirty ? 'No unsaved edits yet' : undefined}`.
- `SourceCard` `Fact sheet` toggle button: `<Tip tip={{ title: open ? 'Hide fact sheet' : 'Inspect fact sheet', description: 'View extracted facts, quotes, and wording overlap for this source.' }}>`.
- `Provenance` `"No source cited"` dot: replace `title="No source cited"` with `<Tip tip={{ title: 'No source cited', description: 'This claim is not linked to any extracted source.' }}>`.
- `Decision` actions: `Approve`, `Reject`, `Mark as published`, `Move back to review`, `Delete` — each with clear `tip` + `disabledReason={lockedReason}` when `editing`.
- `ExportButton` (`Copy Markdown`, `JSON`) and `PdfButton` (`PDF`): replace native `title` on `PdfButton` and add `tip` to `Copy Markdown` and `JSON`.
- `Regenerate`: `Move back to review`, `Style` select `tip`, `Rewrite draft` button with `tip={{ title: 'Rewrite draft', description: 'Re-generate the story in the chosen style and re-run checks.', effect: 'ai' }}` and `disabledReason={editing ? 'Save or cancel your text edits first.' : undefined}`.
- `AiTools`:
  - `Suggest headlines` button: replace `title={locked ?? undefined}` with `tip={{ title: ideas ? 'More headline ideas' : 'Suggest headlines', description: 'Generate five alternative headline and dek angles.', effect: 'ai' }}` and `disabledReason={locked ?? undefined}`.
  - Headline option buttons: replace `title="Use this headline"` with `<Tip tip={{ title: 'Apply headline', description: 'Replace the current headline and dek with this suggestion.' }}>`.
  - 5 `POLISH` buttons: replace `title={locked ?? p.hint}` with `tip={{ title: p.label, description: p.hint, effect: 'ai' }}` and `disabledReason={locked ?? undefined}`.
- `Checks`: `Re-run` and `Re-run checks now` buttons: replace native `title` with `tip={{ title: 'Re-run checks', description: 'Re-run wording originality and AI fact checking against current text.', effect: 'ai' }}`.
- `ImagePicker`:
  - Search submit button: replace native `title` with `tip={{ title: 'Search free photos', description: 'Search Pexels, Unsplash, and Wikimedia Commons.', effect: 'ai' }}` and `disabledReason={q.length < 2 ? 'Type at least 2 characters' : undefined}`.
  - Image candidate buttons: replace `title={`${c.credit}...`}` with `<Tip tip={{ title: c.credit || 'Candidate photo', description: [c.license, !c.safe ? 'Reference only — verify licensing before publishing' : 'Free-licensed photo'].filter(Boolean).join(' · ') }}>`.
- `Feedback`: `Good draft` / `Poor draft` rating buttons and `Save note` button with `<Tip>` / `tip`.

- [ ] **Step 3: Add tooltips in `Settings.tsx`**

- Prompt category tabs: wrap each button in `<Tip tip={{ title: v.title, description: v.desc }}>`.
- `History` (`Show/hide previous saved prompt versions`), `Reset` (`Restore default prompt text as a new version`), `Save as v{version + 1}` (with `disabledReason`), and `Load` version button (`Copy this historical prompt into the editor`).

- [ ] **Step 4: Run lint & build**

Run from `frontend/`:

```powershell
npm run lint; npm run build
```

Expected: 0 lint errors, clean build.

- [ ] **Step 5: Commit Task 5**

```powershell
git add frontend/src/pages/Dashboard.tsx frontend/src/pages/Queue.tsx frontend/src/pages/Review.tsx frontend/src/pages/Settings.tsx; git commit -m "feat(frontend): add editorial tooltips to Dashboard, Queue, Review, and Settings"
```

---

### Task 6: Discovery, Transcript & Potomac24 Pages

**Files:**
- Modify: `frontend/src/pages/Stories.tsx:66-425`
- Modify: `frontend/src/pages/Transcript.tsx:268-521`
- Modify: `frontend/src/pages/Sources.tsx:43-321`
- Modify: `frontend/src/components/NewsScan.tsx:124-716`
- Modify: `frontend/src/pages/Potomac24.tsx:23-436`
- Modify: `frontend/src/pages/Potomac24SourceList.tsx:233-597`

**Interfaces:**
- Consumes: `Tip` from `../components/Tooltip` (`./Tooltip` inside `NewsScan.tsx`), `Button` / `Toggle` / `Select` `tip` & `disabledReason` from `../components/ui` (`./ui` inside `NewsScan.tsx`)

- [ ] **Step 1: Upgrade `Stories.tsx` and `Transcript.tsx`**

- **`Stories.tsx`:**
  - `Time window` and `Minimum outlets` `<Select>`s (`tip`).
  - Story title toggle and `Show/Hide articles` button (`<Tip>`).
  - `Open update draft`, `Write an update` (replace native `title` with `tip={{ title: 'Write an update', description: 'Rewrite the published story with new facts for review without changing the live story.', effect: 'ai' }}`), `Open draft`, `Write draft` (`effect: 'ai'`), `Ignore`/`Restore story`.
  - `Tick all` / `Untick all` (replace native `title` with `<Tip>` + `disabled`), article checkboxes and `no text yet` spans (replace `title={reason}` with `<Tip>`), `SelectionBar` (`Clear`, `Build article with AI` `effect: 'ai'`), and `ComposeDialog` (`Close`, remove item `X`, `Style`, `Cancel`, `Write article` `effect: 'ai'`, truncated article title `title={a.title}` -> `<Tip>`).
- **`Transcript.tsx`:**
  - `Start over`, `Open file`, suggestion `+` chips (with disabled reason if already included), `Add photos`, `PhotoRow` `IconBtn` (replace `title={label}` with `<Tip>`), photo filename truncation `title={photo.name}` -> `<Tip>`, `Try again`, `Style` `<Select>`, and `Write the story` `<Button>` (`effect: 'hero'`, `disabledReason={blocker ?? undefined}`).

- [ ] **Step 2: Upgrade `Sources.tsx` and `NewsScan.tsx`**

- **`Sources.tsx`:**
  - `Add source`, source row button (`Edit source settings and feed test`), `Toggle` (`Pause` / `Resume`), `Close` (`X`), `Test source`, `Save changes` / `Add source`, `Delete`, suggested feed cards (`Prefill the form with this feed`), and `last_error` truncated `title={s.last_error}` -> `<Tip>`.
- **`NewsScan.tsx`:**
  - Scan mode tabs (`Free public feeds`, `Your sources`), `Get latest news` / `Refresh` (`effect: 'hero'`, replace native `title` with `disabledReason`), `scanned` timestamp (replace `title` with `<Tip>`), kind filter tabs (replace `title={k.hint}` with `<Tip>`), `OrgChip`, timeline `GroupHeader` (year/month collapse), `ScanRow` pick checkbox (replace `title` on `<label>` with `<Tip>`), row expand button, `Write a story from this` (`effect: 'ai'`, replace `title` with `tip` + `disabledReason`), `Combine with other articles` / `Add to this story` (replace `title` with `tip` + `disabledReason`), `Open original`, `Try again`, `PickBar` (`Clear`, `Write a story` `effect: 'ai'`), `WriteDialog` (`Close`, remove item `X`, truncated `i.title` -> `<Tip>`, `Style`, `Cancel`, `Write story` `effect: 'ai'`), and `KindBadge` (replace native `title` with `<Tip>`).

- [ ] **Step 3: Upgrade `Potomac24.tsx` and `Potomac24SourceList.tsx`**

- **`Potomac24.tsx`:**
  - `Source list` button (replace native `title` with `tip` + `disabledReason`), `Behind the scenes` toggle (`<Tip>`), `Potomac24 list` / `Covered companies` & status `FilterChip`s (replace `title`), `Follow working feeds`, `GapsReportLink` (replace native `title` with `<Tip>`), `CapabilityMatrix` close `X`, channel headers `<th>` (`title={data.channel_legend[c.key]}` -> `<Tip>`), org anchor links (`title={o.name}` -> `<Tip>`), capability cell buttons (`title={cap.note}` -> `<Tip>`), `OrgCard` external links (`title={org.links[k]}` -> `<Tip>`), `FeedRow` URL truncation (`title={feed.url}` -> `<Tip>`), `Test`, `Following`, `Follow`, `Hide preview`.
- **`Potomac24SourceList.tsx`:**
  - Toolbar (`Close`, `Add organization`, `Import spreadsheet`, `Re-check now`, `Download CSV`, `Reset to original` — replacing all native `title`s), status/group `Chip`s (replacing all native `title`s), `Clear filters`, footer `Checked` & `Origin` (replacing native `title`s), `OrgRow` links & `coverage_url` & channel capabilities & health & timestamp & `Test or follow` & `Edit` & `Remove` (replacing all native `title`s), and `OrgForm` (`Back`, `Cancel`, `Save changes` / `Add organization`).

- [ ] **Step 4: Verify zero native DOM `title=` attributes remain, run tests, lint, and build**

Run from repo root / `frontend/`:

```powershell
Select-String -Path "frontend/src/**/*.tsx","frontend/src/*.tsx" -Pattern "\btitle=" | Where-Object { $_.Line -notmatch "<(PageHeader|Empty|NewsScan)\b" -and $_.Line -notmatch "title:\s" }
cd frontend; npm test; npm run lint; npm run build
```

Expected: Zero native DOM `title=` matches; `npm test`, `npm run lint`, and `npm run build` all pass with 0 errors.

- [ ] **Step 5: Commit Task 6**

```powershell
git add frontend/src/pages/Stories.tsx frontend/src/pages/Transcript.tsx frontend/src/pages/Sources.tsx frontend/src/components/NewsScan.tsx frontend/src/pages/Potomac24.tsx frontend/src/pages/Potomac24SourceList.tsx; git commit -m "feat(frontend): add editorial tooltips across Stories, Transcript, Sources, and Potomac24"
```

---

### Task 7: Bundle Chunk Audit & End-to-End Browser Verification

**Files:**
- Read-only verification against `frontend/dist/assets/` and live Vite preview/dev server

- [ ] **Step 1: Verify `three` / `TooltipAuraCanvas` lives in a lazy async chunk**

Run from `frontend/`:

```powershell
Get-ChildItem dist/assets/*.js | Select-Object Name, Length
```

Expected: `TooltipAuraCanvas-*.js` and the shared `three` chunk are separate from `index-*.js`.

- [ ] **Step 2: Run live browser verification in light & dark themes**

Start frontend dev/preview server and verify via browser automation:
1. Initial page load (`Login` or `Dashboard`) downloads zero `TooltipAuraCanvas` chunk until hovering a featured `hero` / `ai` control (`RunButton` or `Search`).
2. Hovering sidebar nav items opens rich 2-part tooltips after ~280ms and scrubs at 0ms between adjacent items without flicker.
3. Hovering a featured `hero` / `ai` control (`Collect new articles now`, `Search`, `Write the story`, `Suggest headlines`, etc.) loads `TooltipAuraCanvas`, draws the animated Three.js shader aura + drifting sparks cleanly with zero WebGL or console errors, and drops to idle when closed.
4. Hovering a disabled control (`Save changes` with empty fields, `ImagePicker` search with `< 2` chars) displays the `disabledReason` in `text-accent`.
5. Opening a `<dialog>` modal (`WriteDialog`, `ComposeDialog`, `SourceListDialog`, or `ConfirmDialog`) and hovering buttons inside it renders the tooltip cleanly *above* the modal backdrop.
6. Switching light ↔ dark theme updates card and Three.js aura colors accurately; toggling `prefers-reduced-motion: reduce` disables WebGL motion cleanly.

---

## Plan Self-Review

- **Spec coverage:** Every file, timing constant, Top-Layer `popover="manual"` mechanism, disabled-trigger handling, lazy Three.js shader aura (`TooltipAuraCanvas` + `tooltipAuraScene.ts`), `ui.tsx` extensions, and full page/component native `title` replacement inventory from [2026-11-28-editorial-threejs-tooltips-design.md](../specs/2026-11-28-editorial-threejs-tooltips-design.md) maps cleanly to Tasks 1–7.
- **Placeholder scan:** No `TBD`/`TODO` or unimplemented helper references remain; exact TypeScript types (`TipSpec`, `TipProp`, `TooltipPlacementResult`, `TooltipAuraTarget`, `TooltipAuraSceneHandle`) are consistent across all tasks.
- **Type & lint alignment:** Verified against `tsconfig.app.json` (`erasableSyntaxOnly`, `verbatimModuleSyntax`) and `.oxlintrc.json` (`react/only-export-components`).
