# Three.js Campfire Server Wake-Up Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Show a staged Three.js "lighting up the fire in the woods" cold-start screen when the API takes longer than 500ms to wake up (such as Render free tier), then smoothly transition into NewsAI's Dashboard or Login once `GET /api/health` succeeds.

**Architecture:** A lightweight, zero-Three-dependency `ServerWakeGate` wraps the main view in `App.tsx` and probes `GET /api/health` immediately on mount. Warm servers (`< 500ms`) skip straight into the app without ever downloading `three`; cold servers dynamically load `WakeupCampfire` (mounting an imperative `CampfireWorld` WebGL scene with staged ignition, sparks, pointer parallax, click-to-stoke, reduced-motion, and SVG/CSS fallback) until `/api/health` returns `{ ok: true }`.

**Tech Stack:** React 19 (`^19.3.1`), TypeScript (`~7.0.2` with `erasableSyntaxOnly` + `verbatimModuleSyntax`), Vite 8, Tailwind CSS v4, `three` + `@types/three`, `lucide-react`, `oxlint`, Node 22 native `--test` runner.

## Global Constraints

- Probe endpoint is `GET ${BASE}/api/health` returning `{ ok: true }` (`backend/app/main.py:41-43`); treat network/CORS errors and HTTP 5xx (e.g. Render `502`/`503`/`504`) as "still waking", never triggering `newsai:logout`.
- Warm threshold: `500ms`; warm loads must never download or import `three`.
- `three` must live exclusively behind a dynamic `import()` inside `ServerWakeGate`.
- Respect `frontend/tsconfig.app.json` (`erasableSyntaxOnly: true`, `verbatimModuleSyntax: true`, `noUnusedLocals: true`, `noUnusedParameters: true`) and `frontend/.oxlintrc.json` (`react/rules-of-hooks`, `react/only-export-components`).
- Honor `prefers-reduced-motion: reduce`, provide a WebGL-failure fallback, clean up StrictMode double-mounts cleanly, support `?wakeup=1` preview (`6_500ms` floor + Skip preview), and surface a manual **Retry now** control after `90_000ms`.
- Verify with `npm test`, `npm run lint`, `npm run build` (`tsc -b && vite build`), and live browser testing.

---

### Task 1: Add `three` Dependencies and Configure Node 22 Test Runner

**Files:**
- Modify: `frontend/package.json:1-37`
- Modify: `frontend/tsconfig.node.json:1-23`
- Modify: `frontend/package-lock.json` (via `npm install`)

**Interfaces:**
- Produces: `three` and `@types/three` installed in `frontend/`, `npm test` script running `node --test tests/*.test.ts`, and `tsconfig.node.json` type-checking `tests/*.test.ts` with `@types/node`.

- [ ] **Step 1: Update `frontend/package.json` to add `test` script, `three`, and `@types/three`**

Read `frontend/package.json` first if needed, then edit it so `scripts`, `dependencies`, and `devDependencies` include `"test"`, `"three"`, and `"@types/three"` (keeping existing versions untouched; install resolves exact pinned versions in `package-lock.json`):

```json
{
  "name": "frontend",
  "private": true,
  "version": "0.0.0",
  "type": "module",
  "scripts": {
    "dev": "vite",
    "build": "tsc -b && vite build",
    "lint": "oxlint",
    "preview": "vite preview",
    "test": "node --test tests/*.test.ts"
  },
  "dependencies": {
    "@tanstack/react-query": "^5.108.4",
    "clsx": "^2.1.1",
    "cmdk": "^1.1.1",
    "lucide-react": "^1.80.0",
    "motion": "^14.14.0",
    "react": "^19.3.1",
    "react-dom": "^19.3.1",
    "react-markdown": "^10.1.0",
    "react-router-dom": "^7.18.7",
    "recharts": "^3.11.1",
    "sonner": "^2.0.8",
    "three": "^0.174.0"
  },
  "devDependencies": {
    "@tailwindcss/typography": "^0.5.20",
    "@tailwindcss/vite": "^4.3.5",
    "@types/node": "^24.19.2",
    "@types/react": "^19.3.0",
    "@types/react-dom": "^19.3.0",
    "@types/three": "^0.174.0",
    "@vitejs/plugin-react": "^6.1.2",
    "oxlint": "^1.90.0",
    "tailwindcss": "^4.3.5",
    "typescript": "~7.0.2",
    "vite": "^8.3.6"
  }
}
```

- [ ] **Step 2: Update `frontend/tsconfig.node.json` to include `tests`**

Change line 22 of `frontend/tsconfig.node.json`:

```json
  "include": ["vite.config.ts", "tests"]
```

- [ ] **Step 3: Install npm dependencies and verify `lint` + `build`**

Run from `frontend/`:

```powershell
cd frontend; npm install; npm run lint; npm run build
```

Expected: `three` and `@types/three` install cleanly, `oxlint` passes with 0 errors, and `tsc -b && vite build` exits 0.

- [ ] **Step 4: Commit setup changes**

```powershell
git add frontend/package.json frontend/package-lock.json frontend/tsconfig.node.json; git commit -m "chore(frontend): add three and Node test runner configuration"
```

---

### Task 2: Pure Wake-Up State Model, Health Probe, and `api.health` (TDD)

**Files:**
- Create: `frontend/src/components/wakeup/wakeupModel.ts`
- Create: `frontend/tests/wakeupModel.test.ts`
- Modify: `frontend/src/lib/api.ts:81-86`

**Interfaces:**
- Produces from `frontend/src/components/wakeup/wakeupModel.ts`:
  - Constants: `PROBE_GRACE_MS = 500`, `HEALTH_TIMEOUT_MS = 12_000`, `POLL_INTERVAL_MS = 2_500`, `STALL_POLL_INTERVAL_MS = 5_000`, `STALL_THRESHOLD_MS = 90_000`, `PREVIEW_MIN_MS = 6_500`, `IGNITED_DURATION_MS = 750`
  - Types: `WakePhase = 'probing' | 'waking' | 'ignited' | 'ready'`, `IgnitionStage = { stage: 0 | 1 | 2 | 3 | 4; label: string; intensity: number }`
  - `checkHealth(baseUrl: string, signal?: AbortSignal, fetchImpl?: typeof fetch): Promise<boolean>`
  - `isWakeupPreview(search: string): boolean`
  - `getIgnitionStage(elapsedMs: number, phase: WakePhase, stalled: boolean): IgnitionStage`
  - `nextPollDelayMs(elapsedMs: number): number`
  - `formatElapsed(elapsedMs: number): string`
- Produces from `frontend/src/lib/api.ts`:
  - `api.health: (signal?: AbortSignal) => Promise<boolean>`

- [ ] **Step 1: Write failing unit tests in `frontend/tests/wakeupModel.test.ts`**

```ts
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

test('getIgnitionStage progresses smoothly across cold-start phases', () => {
  const s0 = getIgnitionStage(0, 'waking', false)
  assert.equal(s0.stage, 0)
  assert.equal(s0.label, 'Striking sparks in the cold')
  assert.ok(s0.intensity >= 0.12 && s0.intensity <= 0.28)

  const s1 = getIgnitionStage(6_000, 'waking', false)
  assert.equal(s1.stage, 1)
  assert.equal(s1.label, 'Kindling catching')
  assert.ok(s1.intensity > 0.28 && s1.intensity <= 0.55)

  const s2 = getIgnitionStage(20_000, 'waking', false)
  assert.equal(s2.stage, 2)
  assert.equal(s2.label, 'Warming the clearing')
  assert.ok(s2.intensity > 0.55 && s2.intensity <= 0.8)

  const s3 = getIgnitionStage(45_000, 'waking', false)
  assert.equal(s3.stage, 3)
  assert.equal(s3.label, 'Holding steady — waiting on engine')
  assert.ok(s3.intensity >= 0.8 && s3.intensity <= 0.88)

  const stalled = getIgnitionStage(95_000, 'waking', true)
  assert.equal(stalled.stage, 3)
  assert.equal(stalled.intensity, 0.58)

  const ignited = getIgnitionStage(12_000, 'ignited', false)
  assert.equal(ignited.stage, 4)
  assert.equal(ignited.label, 'Engine lit — opening desk')
  assert.equal(ignited.intensity, 1)
})

test('nextPollDelayMs backs off gently after stall threshold', () => {
  assert.equal(nextPollDelayMs(10_000), POLL_INTERVAL_MS)
  assert.equal(nextPollDelayMs(STALL_THRESHOLD_MS), STALL_POLL_INTERVAL_MS)
})

test('checkHealth returns true only for 200 OK JSON { ok: true }', async () => {
  let receivedUrl = ''
  let receivedCache: RequestCache | undefined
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
```

- [ ] **Step 2: Run unit test to verify it fails**

Run from `frontend/`:

```powershell
cd frontend; npm test
```

Expected: FAIL with module not found for `../src/components/wakeup/wakeupModel.ts`.

- [ ] **Step 3: Implement `frontend/src/components/wakeup/wakeupModel.ts` and add `api.health` in `frontend/src/lib/api.ts`**

Create `frontend/src/components/wakeup/wakeupModel.ts`:

```ts
export const PROBE_GRACE_MS = 500
export const HEALTH_TIMEOUT_MS = 12_000
export const POLL_INTERVAL_MS = 2_500
export const STALL_POLL_INTERVAL_MS = 5_000
export const STALL_THRESHOLD_MS = 90_000
export const PREVIEW_MIN_MS = 6_500
export const IGNITED_DURATION_MS = 750

export type WakePhase = 'probing' | 'waking' | 'ignited' | 'ready'

export interface IgnitionStage {
  stage: 0 | 1 | 2 | 3 | 4
  label: string
  intensity: number
}

export function isWakeupPreview(search: string): boolean {
  const value = new URLSearchParams(search).get('wakeup')
  return value === '1' || value === 'true'
}

export function formatElapsed(elapsedMs: number): string {
  const totalSeconds = Math.max(0, Math.floor(elapsedMs / 1000))
  const minutes = Math.floor(totalSeconds / 60)
  const seconds = totalSeconds % 60
  return `${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`
}

export function nextPollDelayMs(elapsedMs: number): number {
  return elapsedMs >= STALL_THRESHOLD_MS ? STALL_POLL_INTERVAL_MS : POLL_INTERVAL_MS
}

function lerp(start: number, end: number, t: number): number {
  const clamped = Math.min(1, Math.max(0, t))
  return start + (end - start) * clamped
}

export function getIgnitionStage(elapsedMs: number, phase: WakePhase, stalled: boolean): IgnitionStage {
  if (phase === 'ignited' || phase === 'ready') {
    return { stage: 4, label: 'Engine lit — opening desk', intensity: 1 }
  }
  if (stalled) {
    return { stage: 3, label: 'Holding steady — waiting on engine', intensity: 0.58 }
  }
  const ms = Math.max(0, elapsedMs)
  if (ms < 4_000) {
    return {
      stage: 0,
      label: 'Striking sparks in the cold',
      intensity: lerp(0.12, 0.28, ms / 4_000),
    }
  }
  if (ms < 14_000) {
    return {
      stage: 1,
      label: 'Kindling catching',
      intensity: lerp(0.28, 0.55, (ms - 4_000) / 10_000),
    }
  }
  if (ms < 32_000) {
    return {
      stage: 2,
      label: 'Warming the clearing',
      intensity: lerp(0.55, 0.8, (ms - 14_000) / 18_000),
    }
  }
  return {
    stage: 3,
    label: 'Holding steady — waiting on engine',
    intensity: lerp(0.8, 0.88, Math.min(1, (ms - 32_000) / 18_000)),
  }
}

export async function checkHealth(
  baseUrl: string,
  signal?: AbortSignal,
  fetchImpl: typeof fetch = fetch,
): Promise<boolean> {
  try {
    const res = await fetchImpl(`${baseUrl}/api/health`, {
      method: 'GET',
      cache: 'no-store',
      signal,
    })
    if (!res.ok) return false
    const body: unknown = await res.json()
    return typeof body === 'object' && body !== null && (body as { ok?: unknown }).ok === true
  } catch {
    return false
  }
}
```

Modify `frontend/src/lib/api.ts`:
Import `checkHealth` at the top and add `health` at the top of the `api` object:

```ts
import { checkHealth } from '../components/wakeup/wakeupModel'
```

And inside `export const api = {`:

```ts
  health: (signal?: AbortSignal) => checkHealth(BASE, signal),
```

- [ ] **Step 4: Run tests, lint, and build**

```powershell
cd frontend; npm test; npm run lint; npm run build
```

Expected: All unit tests in `tests/wakeupModel.test.ts` pass, `oxlint` passes, `tsc -b && vite build` passes.

- [ ] **Step 5: Commit Task 2**

```powershell
git add frontend/src/components/wakeup/wakeupModel.ts frontend/tests/wakeupModel.test.ts frontend/src/lib/api.ts; git commit -m "feat(frontend): add wakeup state model and resilient health probe"
```

---

### Task 3: Three.js Twilight Pine Clearing & Campfire Engine (`CampfireWorld.ts`)

**Files:**
- Create: `frontend/src/components/wakeup/CampfireWorld.ts`

**Interfaces:**
- Consumes: `three` package
- Produces:
  - `export interface CampfireWorldHandle { setIntensity: (value: number) => void; setReducedMotion: (reduced: boolean) => void; stoke: () => void; dispose: () => void }`
  - `export function createCampfireWorld(container: HTMLElement, options?: { initialIntensity?: number; reducedMotion?: boolean }): CampfireWorldHandle`

- [ ] **Step 1: Write `frontend/src/components/wakeup/CampfireWorld.ts`**

Create the self-contained Three.js WebGL scene with:
- Deterministic seeded PRNG (`mulberry32`) so the pine forest clearing, stars, terrain jitter, and hearth stones compose cleanly on every mount.
- Twilight sky gradient `ShaderMaterial` sphere (`BackSide`) + subtle twinkling stars + `FogExp2`.
- Displaced low-poly forest floor (`PlaneGeometry(72, 72, 36, 36)` with vertex colors kept flat around the central hearth radius `< 3.5` and rising gently around the outer rim).
- Ring of 32 faceted evergreen pine trees (cylinder trunks + 3–4 stacked low-poly cones) and 10 faceted clearing stones/boulders.
- Hearth stone ring (11 stones) + 6 crossed split logs + glowing central ember bed (`MeshStandardMaterial` with dynamic emissive strength).
- Multi-layered procedural GLSL campfire flame (`uTime`, `uIntensity`, `uBoost` uniforms, additive blending, clay `#c15f3c` → orange `#f08a38` → bright core gold `#ffe39f`) + flickering warm `PointLight` + cool dim `HemisphereLight`.
- Fixed-size `Points` buffers (no per-frame allocations) for 140 rising sparks/embers (with radial burst injection on `stoke()`), 42 soft early-kindling smoke particles, and 36 subtle outer-forest fireflies.
- Damped pointer parallax, `ResizeObserver`, `devicePixelRatio` capped at `2`, `prefers-reduced-motion` support, and complete WebGL + DOM `<canvas>` cleanup in `dispose()` (safe under React 19 `<StrictMode>`).

```ts
import {
  ACESFilmicToneMapping,
  AdditiveBlending,
  BackSide,
  BufferAttribute,
  BufferGeometry,
  CanvasTexture,
  Color,
  ConeGeometry,
  CylinderGeometry,
  DodecahedronGeometry,
  DoubleSide,
  FogExp2,
  Group,
  HemisphereLight,
  IcosahedronGeometry,
  Mesh,
  MeshBasicMaterial,
  MeshStandardMaterial,
  NormalBlending,
  PerspectiveCamera,
  PlaneGeometry,
  PointLight,
  Points,
  PointsMaterial,
  Scene,
  ShaderMaterial,
  SphereGeometry,
  SRGBColorSpace,
  WebGLRenderer,
} from 'three'
import type { Material, Texture } from 'three'

export interface CampfireWorldHandle {
  setIntensity: (value: number) => void
  setReducedMotion: (reduced: boolean) => void
  stoke: () => void
  dispose: () => void
}

export interface CampfireWorldOptions {
  initialIntensity?: number
  reducedMotion?: boolean
}

function mulberry32(seed: number): () => number {
  let a = seed >>> 0
  return () => {
    a = (a + 0x6d2b79f5) >>> 0
    let t = Math.imul(a ^ (a >>> 15), 1 | a)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

function createSoftSpriteTexture(): CanvasTexture {
  const canvas = document.createElement('canvas')
  canvas.width = 64
  canvas.height = 64
  const ctx = canvas.getContext('2d')
  if (ctx) {
    const grad = ctx.createRadialGradient(32, 32, 0, 32, 32, 32)
    grad.addColorStop(0, 'rgba(255, 255, 255, 1)')
    grad.addColorStop(0.35, 'rgba(255, 240, 210, 0.72)')
    grad.addColorStop(1, 'rgba(255, 200, 140, 0)')
    ctx.fillStyle = grad
    ctx.fillRect(0, 0, 64, 64)
  }
  const tex = new CanvasTexture(canvas)
  tex.colorSpace = SRGBColorSpace
  return tex
}

const SKY_VERT = /* glsl */ `
varying vec3 vWorldPos;
void main() {
  vec4 wp = modelMatrix * vec4(position, 1.0);
  vWorldPos = wp.xyz;
  gl_Position = projectionMatrix * viewMatrix * wp;
}
`

const SKY_FRAG = /* glsl */ `
uniform float uIntensity;
varying vec3 vWorldPos;
void main() {
  float h = clamp(normalize(vWorldPos).y * 1.15 + 0.08, 0.0, 1.0);
  vec3 horizon = mix(vec3(0.095, 0.125, 0.21), vec3(0.16, 0.13, 0.16), uIntensity * 0.45);
  vec3 mid = vec3(0.055, 0.075, 0.135);
  vec3 zenith = vec3(0.025, 0.032, 0.058);
  vec3 col = mix(horizon, mid, smoothstep(0.0, 0.35, h));
  col = mix(col, zenith, smoothstep(0.3, 0.95, h));
  gl_FragColor = vec4(col, 1.0);
}
`

const FLAME_VERT = /* glsl */ `
uniform float uTime;
uniform float uIntensity;
uniform float uBoost;
uniform float uPhase;
varying vec2 vUv;

void main() {
  vUv = uv;
  vec3 pos = position;
  float h = clamp(uv.y, 0.0, 1.0);
  float power = clamp(uIntensity + uBoost * 0.45, 0.05, 1.35);

  float swayA = sin(uTime * 5.2 + h * 5.0 + uPhase) * 0.12 * h * h;
  float swayB = cos(uTime * 7.8 - h * 6.4 + uPhase * 1.7) * 0.07 * h;
  pos.x += (swayA + swayB) * (0.4 + power * 0.7);
  pos.z += sin(uTime * 4.4 + h * 4.3 + uPhase * 2.1) * 0.08 * h * (0.4 + power * 0.7);
  pos.y *= 0.22 + power * 0.98;
  float width = mix(0.55, 1.15, clamp(power, 0.0, 1.2));
  pos.x *= width;
  pos.z *= width;

  gl_Position = projectionMatrix * modelViewMatrix * vec4(pos, 1.0);
}
`

const FLAME_FRAG = /* glsl */ `
uniform float uTime;
uniform float uIntensity;
uniform float uBoost;
uniform float uPhase;
varying vec2 vUv;

float hash(vec2 p) {
  return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453);
}

float noise(vec2 p) {
  vec2 i = floor(p);
  vec2 f = fract(p);
  vec2 u = f * f * (3.0 - 2.0 * f);
  return mix(
    mix(hash(i + vec2(0.0, 0.0)), hash(i + vec2(1.0, 0.0)), u.x),
    mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), u.x),
    u.y
  );
}

void main() {
  float h = vUv.y;
  float n1 = noise(vec2(vUv.x * 4.5 + uPhase, h * 4.2 - uTime * 3.1));
  float n2 = noise(vec2(vUv.x * 9.0 - uPhase, h * 7.0 - uTime * 5.2));
  float n = n1 * 0.65 + n2 * 0.35;

  float power = clamp(uIntensity + uBoost * 0.5, 0.0, 1.35);
  float edge = smoothstep(0.02, 0.22, h) * (1.0 - smoothstep(0.32, 0.98, h + (1.0 - n) * 0.26));
  float alpha = edge * smoothstep(0.06, 0.28, power + 0.05) * 0.9;
  if (alpha < 0.01) discard;

  vec3 clay = vec3(0.76, 0.31, 0.16);
  vec3 amber = vec3(0.96, 0.56, 0.22);
  vec3 gold = vec3(1.0, 0.87, 0.58);

  vec3 col = mix(clay, amber, smoothstep(0.08, 0.55, n + (1.0 - h) * 0.25));
  col = mix(col, gold, smoothstep(0.55, 0.92, (1.0 - h) * 0.7 + n * 0.45) * clamp(power, 0.2, 1.2));

  gl_FragColor = vec4(col * (1.1 + power * 0.45), alpha);
}
`

export function createCampfireWorld(
  container: HTMLElement,
  options: CampfireWorldOptions = {},
): CampfireWorldHandle {
  const rng = mulberry32(20261127)
  const disposables: Array<{ dispose: () => void }> = []
  const trackGeo = <T extends BufferGeometry>(g: T): T => {
    disposables.push(g)
    return g
  }
  const trackMat = <T extends Material>(m: T): T => {
    disposables.push(m)
    return m
  }
  const trackTex = <T extends Texture>(t: T): T => {
    disposables.push(t)
    return t
  }

  const width = Math.max(container.clientWidth, 1)
  const height = Math.max(container.clientHeight, 1)

  const renderer = new WebGLRenderer({ antialias: true, powerPreference: 'high-performance' })
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2))
  renderer.setSize(width, height)
  renderer.outputColorSpace = SRGBColorSpace
  renderer.toneMapping = ACESFilmicToneMapping
  renderer.toneMappingExposure = 1.08
  renderer.domElement.style.display = 'block'
  renderer.domElement.style.width = '100%'
  renderer.domElement.style.height = '100%'
  container.appendChild(renderer.domElement)

  const scene = new Scene()
  scene.fog = new FogExp2(0x0d1220, 0.032)

  const camera = new PerspectiveCamera(46, width / height, 0.1, 140)
  const baseCamPos = { x: 0, y: 3.15, z: 9.8 }
  const baseLookAt = { x: 0, y: 1.05, z: 0 }
  camera.position.set(baseCamPos.x, baseCamPos.y, baseCamPos.z)
  camera.lookAt(baseLookAt.x, baseLookAt.y, baseLookAt.z)

  let targetIntensity = options.initialIntensity ?? 0.16
  let currentIntensity = targetIntensity
  let reducedMotion = options.reducedMotion ?? false
  let boost = 0
  let pointerX = 0
  let pointerY = 0
  let smoothPointerX = 0
  let smoothPointerY = 0

  // Sky dome
  const skyUniforms = { uIntensity: { value: currentIntensity } }
  const skyMat = trackMat(
    new ShaderMaterial({
      uniforms: skyUniforms,
      vertexShader: SKY_VERT,
      fragmentShader: SKY_FRAG,
      side: BackSide,
      depthWrite: false,
    }),
  )
  const sky = new Mesh(trackGeo(new SphereGeometry(80, 24, 16)), skyMat)
  scene.add(sky)

  // Stars
  const starCount = 190
  const starPositions = new Float32Array(starCount * 3)
  for (let i = 0; i < starCount; i++) {
    const theta = rng() * Math.PI * 2
    const phi = rng() * Math.PI * 0.42
    const r = 64
    starPositions[i * 3] = r * Math.sin(phi) * Math.cos(theta)
    starPositions[i * 3 + 1] = r * Math.cos(phi) + 4
    starPositions[i * 3 + 2] = r * Math.sin(phi) * Math.sin(theta)
  }
  const starGeo = trackGeo(new BufferGeometry())
  starGeo.setAttribute('position', new BufferAttribute(starPositions, 3))
  const spriteTex = trackTex(createSoftSpriteTexture())
  const starMat = trackMat(
    new PointsMaterial({
      color: 0xdce6ff,
      size: 0.48,
      map: spriteTex,
      transparent: true,
      opacity: 0.65,
      depthWrite: false,
      blending: AdditiveBlending,
    }),
  )
  scene.add(new Points(starGeo, starMat))

  // Ambient twilight + warm hearth lights
  const hemiLight = new HemisphereLight(0x3a4d75, 0x111319, 0.72)
  scene.add(hemiLight)

  const fireLight = new PointLight(0xff8c42, 1.5, 24, 1.7)
  fireLight.position.set(0, 1.25, 0)
  scene.add(fireLight)

  const emberFillLight = new PointLight(0xd97757, 0.8, 8, 2)
  emberFillLight.position.set(0, 0.4, 0)
  scene.add(emberFillLight)

  // Low-poly forest clearing terrain
  const groundGeo = trackGeo(new PlaneGeometry(74, 74, 36, 36))
  groundGeo.rotateX(-Math.PI / 2)
  const gPos = groundGeo.attributes.position
  const gColors = new Float32Array(gPos.count * 3)
  const earthCol = new Color(0x1b1d1b)
  const mossCol = new Color(0x1f2822)
  const tempCol = new Color()
  for (let i = 0; i < gPos.count; i++) {
    const x = gPos.getX(i)
    const z = gPos.getZ(i)
    const dist = Math.hypot(x, z)
    if (dist > 3.6) {
      const hill = Math.min(2.6, (dist - 3.6) * 0.085) * (0.65 + 0.35 * Math.sin(x * 0.32) * Math.cos(z * 0.28))
      const jitter = (rng() - 0.5) * 0.32
      gPos.setY(i, hill + jitter)
    } else {
      gPos.setY(i, (rng() - 0.5) * 0.04)
    }
    tempCol.copy(earthCol).lerp(mossCol, Math.min(1, dist / 14) * (0.5 + rng() * 0.5))
    gColors[i * 3] = tempCol.r
    gColors[i * 3 + 1] = tempCol.g
    gColors[i * 3 + 2] = tempCol.b
  }
  groundGeo.setAttribute('color', new BufferAttribute(gColors, 3))
  groundGeo.computeVertexNormals()
  const groundMat = trackMat(
    new MeshStandardMaterial({
      vertexColors: true,
      roughness: 0.96,
      metalness: 0.02,
      flatShading: true,
    }),
  )
  scene.add(new Mesh(groundGeo, groundMat))

  // Surrounding pine forest ring
  const trunkGeo = trackGeo(new CylinderGeometry(0.16, 0.26, 1.5, 6))
  const trunkMat = trackMat(new MeshStandardMaterial({ color: 0x3b2a22, roughness: 0.95, flatShading: true }))
  const pineCones = [
    trackGeo(new ConeGeometry(1.45, 2.3, 7)),
    trackGeo(new ConeGeometry(1.16, 2.05, 7)),
    trackGeo(new ConeGeometry(0.84, 1.8, 6)),
  ]
  const pineColors = [0x1c2f27, 0x22382e, 0x182722, 0x263d31]
  const pineMats = pineColors.map((c) =>
    trackMat(new MeshStandardMaterial({ color: c, roughness: 0.92, flatShading: true })),
  )

  const forestGroup = new Group()
  const treeCount = 34
  for (let i = 0; i < treeCount; i++) {
    const ring = i < 16 ? 0 : 1
    const baseAngle = (i / (ring === 0 ? 16 : treeCount - 16)) * Math.PI * 2
    const angle = baseAngle + (rng() - 0.5) * 0.24
    // Leave a slight front viewing corridor around +Z so the camera sees the campfire unobstructed
    if (ring === 0 && Math.abs(Math.sin(angle)) < 0.34 && Math.cos(angle) > 0.7) continue
    const radius = (ring === 0 ? 7.6 : 12.2) + rng() * 3.8
    const tree = new Group()
    const scale = (ring === 0 ? 0.95 : 1.15) + rng() * 0.55

    const trunk = new Mesh(trunkGeo, trunkMat)
    trunk.position.y = 0.75
    tree.add(trunk)

    const mat = pineMats[Math.floor(rng() * pineMats.length)]
    const tiers = 3
    for (let t = 0; t < tiers; t++) {
      const cone = new Mesh(pineCones[t], mat)
      cone.position.y = 1.9 + t * 1.18
      cone.rotation.y = rng() * Math.PI
      tree.add(cone)
    }

    tree.position.set(Math.sin(angle) * radius, 0, Math.cos(angle) * radius)
    tree.scale.setScalar(scale)
    tree.rotation.z = (rng() - 0.5) * 0.05
    tree.rotation.x = (rng() - 0.5) * 0.05
    forestGroup.add(tree)
  }
  scene.add(forestGroup)

  // Clearing rocks for silhouette depth
  const boulderGeo = trackGeo(new DodecahedronGeometry(0.55, 0))
  const rockMat = trackMat(new MeshStandardMaterial({ color: 0x3b3e42, roughness: 0.94, flatShading: true }))
  for (let i = 0; i < 10; i++) {
    const angle = (i / 10) * Math.PI * 2 + rng() * 0.3
    const radius = 5.4 + rng() * 5.2
    const rock = new Mesh(boulderGeo, rockMat)
    rock.position.set(Math.sin(angle) * radius, 0.14, Math.cos(angle) * radius)
    rock.scale.set(0.7 + rng() * 0.9, 0.45 + rng() * 0.45, 0.7 + rng() * 0.8)
    rock.rotation.set(rng() * 1.5, rng() * 3.1, 0)
    scene.add(rock)
  }

  // Campfire hearth: stone ring + split logs + ember bed
  const hearthGroup = new Group()
  const stoneGeo = trackGeo(new IcosahedronGeometry(0.26, 0))
  const stoneMat = trackMat(new MeshStandardMaterial({ color: 0x4b4c4e, roughness: 0.92, flatShading: true }))
  const stoneCount = 12
  for (let i = 0; i < stoneCount; i++) {
    const a = (i / stoneCount) * Math.PI * 2
    const stone = new Mesh(stoneGeo, stoneMat)
    stone.position.set(Math.cos(a) * 1.12, 0.12, Math.sin(a) * 1.12)
    stone.scale.set(1.15 + rng() * 0.35, 0.7 + rng() * 0.25, 0.95 + rng() * 0.3)
    stone.rotation.set(rng(), rng(), rng())
    hearthGroup.add(stone)
  }

  const logGeo = trackGeo(new CylinderGeometry(0.11, 0.13, 1.75, 6))
  const logMat = trackMat(new MeshStandardMaterial({ color: 0x452c20, roughness: 0.9, flatShading: true }))
  for (let i = 0; i < 6; i++) {
    const a = (i / 6) * Math.PI * 2 + 0.22
    const log = new Mesh(logGeo, logMat)
    log.position.set(Math.cos(a) * 0.34, 0.34, Math.sin(a) * 0.34)
    log.rotation.order = 'YXZ'
    log.rotation.y = -a + Math.PI / 2
    log.rotation.x = 0.92 + (rng() - 0.5) * 0.08
    hearthGroup.add(log)
  }

  const emberMat = trackMat(
    new MeshStandardMaterial({
      color: 0x2c140e,
      emissive: new Color(0xd95f32),
      emissiveIntensity: 0.8,
      roughness: 0.85,
      flatShading: true,
    }),
  )
  const emberBed = new Mesh(trackGeo(new CylinderGeometry(0.75, 0.88, 0.12, 10)), emberMat)
  emberBed.position.y = 0.07
  hearthGroup.add(emberBed)
  scene.add(hearthGroup)

  // Layered procedural flame planes
  const flameMaterials: ShaderMaterial[] = []
  const flamePlaneGeo = trackGeo(new PlaneGeometry(1.35, 2.25, 10, 14))
  flamePlaneGeo.translate(0, 1.05, 0)
  for (let i = 0; i < 4; i++) {
    const mat = trackMat(
      new ShaderMaterial({
        uniforms: {
          uTime: { value: 0 },
          uIntensity: { value: currentIntensity },
          uBoost: { value: 0 },
          uPhase: { value: i * 1.57 },
        },
        vertexShader: FLAME_VERT,
        fragmentShader: FLAME_FRAG,
        transparent: true,
        depthWrite: false,
        blending: AdditiveBlending,
        side: DoubleSide,
      }),
    )
    const mesh = new Mesh(flamePlaneGeo, mat)
    mesh.position.y = 0.18
    mesh.rotation.y = (i * Math.PI) / 4
    flameMaterials.push(mat)
    scene.add(mesh)
  }

  // Rising sparks / embers pool
  const sparkCount = 140
  const sparkPos = new Float32Array(sparkCount * 3)
  const sparkLife = new Float32Array(sparkCount)
  const sparkSpeed = new Float32Array(sparkCount)
  const sparkSeed = new Float32Array(sparkCount)
  const resetSpark = (idx: number, burst = false) => {
    const a = rng() * Math.PI * 2
    const r = rng() * (burst ? 0.55 : 0.45)
    sparkPos[idx * 3] = Math.cos(a) * r
    sparkPos[idx * 3 + 1] = 0.28 + rng() * 0.35
    sparkPos[idx * 3 + 2] = Math.sin(a) * r
    sparkLife[idx] = burst ? 0.05 + rng() * 0.2 : rng()
    sparkSpeed[idx] = (burst ? 2.2 : 1.0) + rng() * 1.6
    sparkSeed[idx] = rng() * 10
  }
  for (let i = 0; i < sparkCount; i++) resetSpark(i, false)

  const sparkGeo = trackGeo(new BufferGeometry())
  sparkGeo.setAttribute('position', new BufferAttribute(sparkPos, 3))
  const sparkMat = trackMat(
    new PointsMaterial({
      color: 0xffb366,
      size: 0.18,
      map: spriteTex,
      transparent: true,
      opacity: 0.85,
      depthWrite: false,
      blending: AdditiveBlending,
    }),
  )
  scene.add(new Points(sparkGeo, sparkMat))

  // Soft kindling smoke particles
  const smokeCount = 42
  const smokePos = new Float32Array(smokeCount * 3)
  const smokeLife = new Float32Array(smokeCount)
  const resetSmoke = (idx: number) => {
    const a = rng() * Math.PI * 2
    const r = rng() * 0.35
    smokePos[idx * 3] = Math.cos(a) * r
    smokePos[idx * 3 + 1] = 0.65 + rng() * 0.4
    smokePos[idx * 3 + 2] = Math.sin(a) * r
    smokeLife[idx] = rng()
  }
  for (let i = 0; i < smokeCount; i++) resetSmoke(i)

  const smokeGeo = trackGeo(new BufferGeometry())
  smokeGeo.setAttribute('position', new BufferAttribute(smokePos, 3))
  const smokeMat = trackMat(
    new PointsMaterial({
      color: 0x8b93a8,
      size: 0.9,
      map: spriteTex,
      transparent: true,
      opacity: 0.14,
      depthWrite: false,
      blending: NormalBlending,
    }),
  )
  scene.add(new Points(smokeGeo, smokeMat))

  // Forest fireflies near outer pines
  const flyCount = 36
  const flyBase = new Float32Array(flyCount * 3)
  const flyPos = new Float32Array(flyCount * 3)
  for (let i = 0; i < flyCount; i++) {
    const a = rng() * Math.PI * 2
    const r = 4.6 + rng() * 6.5
    flyBase[i * 3] = Math.sin(a) * r
    flyBase[i * 3 + 1] = 0.6 + rng() * 2.8
    flyBase[i * 3 + 2] = Math.cos(a) * r
    flyPos[i * 3] = flyBase[i * 3]
    flyPos[i * 3 + 1] = flyBase[i * 3 + 1]
    flyPos[i * 3 + 2] = flyBase[i * 3 + 2]
  }
  const flyGeo = trackGeo(new BufferGeometry())
  flyGeo.setAttribute('position', new BufferAttribute(flyPos, 3))
  const flyMat = trackMat(
    new PointsMaterial({
      color: 0xa6d8b8,
      size: 0.16,
      map: spriteTex,
      transparent: true,
      opacity: 0.42,
      depthWrite: false,
      blending: AdditiveBlending,
    }),
  )
  scene.add(new Points(flyGeo, flyMat))

  const onPointerMove = (e: PointerEvent) => {
    const rect = container.getBoundingClientRect()
    if (rect.width <= 0 || rect.height <= 0) return
    pointerX = ((e.clientX - rect.left) / rect.width) * 2 - 1
    pointerY = ((e.clientY - rect.top) / rect.height) * 2 - 1
  }
  window.addEventListener('pointermove', onPointerMove, { passive: true })

  const resizeObserver = new ResizeObserver((entries) => {
    const entry = entries[0]
    if (!entry) return
    const w = Math.max(entry.contentRect.width, 1)
    const h = Math.max(entry.contentRect.height, 1)
    camera.aspect = w / h
    camera.updateProjectionMatrix()
    renderer.setSize(w, h)
  })
  resizeObserver.observe(container)

  const stoke = () => {
    boost = Math.min(1, boost + 0.55)
    let burstLeft = 28
    for (let i = 0; i < sparkCount && burstLeft > 0; i++) {
      if (sparkLife[i] > 0.55 || i % 5 === 0) {
        resetSpark(i, true)
        burstLeft--
      }
    }
  }

  let rafId = 0
  let lastTime = performance.now()
  let elapsed = 0
  let disposed = false

  const tick = (now: number) => {
    if (disposed) return
    const rawDt = Math.min((now - lastTime) / 1000, 0.05)
    lastTime = now
    const motionScale = reducedMotion ? 0.15 : 1
    elapsed += rawDt * motionScale

    currentIntensity += (targetIntensity - currentIntensity) * Math.min(1, rawDt * 3.2)
    boost = Math.max(0, boost - rawDt * 0.95)
    const effective = Math.min(1.25, currentIntensity + boost * 0.38)

    skyUniforms.uIntensity.value = currentIntensity
    emberMat.emissiveIntensity = 0.35 + effective * 1.65

    const flicker = reducedMotion
      ? 1
      : 0.9 + 0.1 * Math.sin(elapsed * 11.4) + 0.06 * Math.cos(elapsed * 19.3)
    fireLight.intensity = (0.6 + effective * 14.5) * flicker
    fireLight.position.x = reducedMotion ? 0 : Math.sin(elapsed * 8.2) * 0.05
    fireLight.position.z = reducedMotion ? 0 : Math.cos(elapsed * 7.1) * 0.05
    emberFillLight.intensity = 0.4 + effective * 2.8

    for (const mat of flameMaterials) {
      mat.uniforms.uTime.value = elapsed
      mat.uniforms.uIntensity.value = currentIntensity
      mat.uniforms.uBoost.value = boost
    }

    // Update sparks
    const sAttr = sparkGeo.attributes.position as BufferAttribute
    const activeSparks = Math.floor(sparkCount * Math.min(1, 0.25 + effective * 0.8))
    for (let i = 0; i < sparkCount; i++) {
      if (i > activeSparks) {
        sparkPos[i * 3 + 1] = -20
        continue
      }
      sparkLife[i] += rawDt * (0.28 + effective * 0.36) * motionScale
      if (sparkLife[i] >= 1) resetSpark(i, false)
      const t = sparkLife[i]
      const seed = sparkSeed[i]
      sparkPos[i * 3] += Math.sin(elapsed * 2.8 + seed + t * 5) * rawDt * 0.45 * motionScale
      sparkPos[i * 3 + 1] += sparkSpeed[i] * (0.65 + effective * 0.9) * rawDt * motionScale
      sparkPos[i * 3 + 2] += Math.cos(elapsed * 2.5 + seed + t * 4) * rawDt * 0.45 * motionScale
    }
    sAttr.needsUpdate = true
    sparkMat.opacity = Math.min(0.95, 0.35 + effective * 0.65)

    // Update early smoke wisps (fade down as blaze catches)
    const smAttr = smokeGeo.attributes.position as BufferAttribute
    for (let i = 0; i < smokeCount; i++) {
      smokeLife[i] += rawDt * 0.22 * motionScale
      if (smokeLife[i] >= 1) resetSmoke(i)
      smokePos[i * 3] += Math.sin(elapsed * 0.8 + i) * rawDt * 0.16 * motionScale
      smokePos[i * 3 + 1] += rawDt * 0.85 * motionScale
      smokePos[i * 3 + 2] += Math.cos(elapsed * 0.7 + i) * rawDt * 0.16 * motionScale
    }
    smAttr.needsUpdate = true
    smokeMat.opacity = Math.max(0.03, 0.24 - currentIntensity * 0.18)

    // Update fireflies
    const fAttr = flyGeo.attributes.position as BufferAttribute
    for (let i = 0; i < flyCount; i++) {
      flyPos[i * 3] = flyBase[i * 3] + Math.sin(elapsed * 0.7 + i * 1.9) * 0.45
      flyPos[i * 3 + 1] = flyBase[i * 3 + 1] + Math.sin(elapsed * 1.1 + i * 2.3) * 0.28
      flyPos[i * 3 + 2] = flyBase[i * 3 + 2] + Math.cos(elapsed * 0.65 + i * 1.4) * 0.45
    }
    fAttr.needsUpdate = true

    // Subtle damped parallax
    const targetPx = reducedMotion ? 0 : pointerX
    const targetPy = reducedMotion ? 0 : pointerY
    smoothPointerX += (targetPx - smoothPointerX) * Math.min(1, rawDt * 4)
    smoothPointerY += (targetPy - smoothPointerY) * Math.min(1, rawDt * 4)
    const drift = reducedMotion ? 0 : Math.sin(elapsed * 0.35) * 0.18
    camera.position.set(
      baseCamPos.x + smoothPointerX * 0.75 + drift,
      baseCamPos.y - smoothPointerY * 0.28,
      baseCamPos.z,
    )
    camera.lookAt(baseLookAt.x + smoothPointerX * 0.12, baseLookAt.y - smoothPointerY * 0.08, baseLookAt.z)

    renderer.render(scene, camera)
    rafId = requestAnimationFrame(tick)
  }

  rafId = requestAnimationFrame(tick)

  return {
    setIntensity(value: number) {
      targetIntensity = Math.min(1.2, Math.max(0.05, value))
    },
    setReducedMotion(reduced: boolean) {
      reducedMotion = reduced
    },
    stoke() {
      stoke()
    },
    dispose() {
      disposed = true
      cancelAnimationFrame(rafId)
      resizeObserver.disconnect()
      window.removeEventListener('pointermove', onPointerMove)
      for (const item of disposables) item.dispose()
      renderer.dispose()
      renderer.domElement.remove()
    },
  }
}
```

- [ ] **Step 2: Run lint and TypeScript build to verify zero errors in `CampfireWorld.ts`**

```powershell
cd frontend; npm run lint; npm run build
```

Expected: PASS with zero warnings or TS errors (`tsc -b` checks `CampfireWorld.ts` against `erasableSyntaxOnly` and `verbatimModuleSyntax`).

- [ ] **Step 3: Commit Task 3**

```powershell
git add frontend/src/components/wakeup/CampfireWorld.ts; git commit -m "feat(frontend): add Three.js twilight woods campfire scene"
```

---

### Task 4: Editorial HUD, WebGL Fallback & `WakeupCampfire` Host

**Files:**
- Create: `frontend/src/components/wakeup/WakeupCampfire.tsx`

**Interfaces:**
- Consumes: `CampfireWorld.ts` (`createCampfireWorld`, `CampfireWorldHandle`), `wakeupModel.ts` (`WakePhase`, `formatElapsed`, `getIgnitionStage`)
- Produces:
  - `export interface WakeupCampfireProps { phase: WakePhase; elapsedMs: number; stalled: boolean; checkingNow: boolean; preview: boolean; onRetry: () => void; onSkipPreview: () => void }`
  - `export function WakeupCampfire(props: WakeupCampfireProps)`

- [ ] **Step 1: Write `frontend/src/components/wakeup/WakeupCampfire.tsx`**

```tsx
import { Flame, RefreshCw } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { createCampfireWorld } from './CampfireWorld'
import type { CampfireWorldHandle } from './CampfireWorld'
import { formatElapsed, getIgnitionStage } from './wakeupModel'
import type { WakePhase } from './wakeupModel'

export interface WakeupCampfireProps {
  phase: WakePhase
  elapsedMs: number
  stalled: boolean
  checkingNow: boolean
  preview: boolean
  onRetry: () => void
  onSkipPreview: () => void
}

export function WakeupCampfire({
  phase,
  elapsedMs,
  stalled,
  checkingNow,
  preview,
  onRetry,
  onSkipPreview,
}: WakeupCampfireProps) {
  const hostRef = useRef<HTMLDivElement | null>(null)
  const worldRef = useRef<CampfireWorldHandle | null>(null)
  const [webglFailed, setWebglFailed] = useState(false)
  const [stokedOnce, setStokedOnce] = useState(false)
  const stage = getIgnitionStage(elapsedMs, phase, stalled)

  useEffect(() => {
    const container = hostRef.current
    if (!container) return

    const media = window.matchMedia('(prefers-reduced-motion: reduce)')
    try {
      const world = createCampfireWorld(container, {
        initialIntensity: 0.16,
        reducedMotion: media.matches,
      })
      worldRef.current = world

      const onMotionChange = () => world.setReducedMotion(media.matches)
      media.addEventListener('change', onMotionChange)
      return () => {
        media.removeEventListener('change', onMotionChange)
        world.dispose()
        worldRef.current = null
      }
    } catch {
      setWebglFailed(true)
      return undefined
    }
  }, [])

  useEffect(() => {
    worldRef.current?.setIntensity(stage.intensity)
  }, [stage.intensity])

  const handleStoke = () => {
    setStokedOnce(true)
    worldRef.current?.stoke()
  }

  const ignited = phase === 'ignited'

  return (
    <div
      className={`fixed inset-0 z-50 overflow-hidden bg-[#0b0e16] text-[#f4f3ee] transition-opacity duration-500 ${
        ignited ? 'opacity-0' : 'opacity-100'
      }`}
      role="status"
      aria-live="polite"
    >
      {/* Interactive 3D canvas host (or calm SVG/CSS woodland fallback if WebGL is unavailable) */}
      <div
        ref={hostRef}
        onClick={handleStoke}
        className="absolute inset-0 cursor-pointer select-none"
        aria-label="Campfire in the woods"
      >
        {webglFailed && <WoodlandFallback intensity={stage.intensity} />}
      </div>

      {/* Top editorial mark + preview/interaction hints */}
      <div className="pointer-events-none relative z-10 flex items-start justify-between p-5 sm:p-8">
        <div className="flex items-center gap-3">
          <div className="grid size-9 place-items-center rounded-lg bg-[#d97757] text-[#1f1e1d] shadow-[0_8px_24px_-6px_rgba(217,119,87,0.55)]">
            <span className="display text-xl font-extrabold leading-none">N</span>
          </div>
          <div className="leading-tight">
            <div className="display text-[17px] font-bold tracking-tight text-[#f4f3ee]">NewsAI</div>
            <div className="font-mono text-[10px] uppercase tracking-[0.18em] text-[#c2beb2]">Editor&apos;s desk</div>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {!webglFailed && !stokedOnce && (
            <span className="hidden rounded-full border border-[#f4f3ee]/10 bg-[#1f1e1d]/55 px-3 py-1 font-mono text-[11px] text-[#c2beb2] backdrop-blur-sm sm:inline-flex">
              Click woods to stoke the fire
            </span>
          )}
          {preview && (
            <button
              type="button"
              onClick={onSkipPreview}
              className="pointer-events-auto inline-flex h-8 items-center rounded-lg border border-[#f4f3ee]/15 bg-[#1f1e1d]/75 px-3 font-mono text-[11px] text-[#f4f3ee] backdrop-blur-md transition-colors hover:border-[#d97757]/60 hover:text-[#d97757]"
            >
              Skip preview
            </button>
          )}
        </div>
      </div>

      {/* Bottom status card */}
      <div className="pointer-events-none absolute inset-x-0 bottom-0 z-10 flex justify-center p-5 sm:p-8">
        <div className="w-full max-w-md rounded-2xl border border-[#d97757]/25 bg-[#1f1e1d]/75 p-4 text-[#f4f3ee] shadow-2xl backdrop-blur-md sm:p-5">
          <div className="flex items-center justify-between gap-3">
            <div className="flex items-center gap-2.5">
              <span
                className={`size-2.5 rounded-full ${
                  ignited ? 'bg-[#7bc29a]' : 'animate-pulse-dot bg-[#d97757]'
                }`}
              />
              <h1 className="display text-lg font-semibold sm:text-xl">
                {ignited ? 'Engine lit — opening desk' : 'Firing up the engine…'}
              </h1>
            </div>
            <span className="font-mono text-xs tabular-nums text-[#c2beb2]">{formatElapsed(elapsedMs)}</span>
          </div>

          <div className="mt-2 flex items-center gap-2 font-mono text-[11px] uppercase tracking-[0.12em] text-[#c2beb2]">
            <Flame className="size-3.5 shrink-0 text-[#d97757]" />
            <span>{stage.label}</span>
          </div>

          {stalled && !ignited && (
            <div className="pointer-events-auto mt-3.5 flex flex-wrap items-center justify-between gap-3 border-t border-[#f4f3ee]/10 pt-3">
              <p className="text-xs leading-relaxed text-[#c2beb2]">
                Taking longer than usual — the server may still be booting or unreachable.
              </p>
              <button
                type="button"
                onClick={onRetry}
                disabled={checkingNow}
                className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-lg bg-[#d97757] px-3 text-xs font-medium text-[#1f1e1d] transition-colors hover:bg-[#e48b6d] disabled:opacity-60"
              >
                <RefreshCw className={`size-3.5 ${checkingNow ? 'animate-spin' : ''}`} />
                {checkingNow ? 'Checking…' : 'Retry now'}
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

function WoodlandFallback({ intensity }: { intensity: number }) {
  const glowScale = 0.75 + intensity * 0.55
  return (
    <div
      className="relative grid size-full place-items-center overflow-hidden"
      style={{
        background:
          'radial-gradient(circle at 50% 62%, rgba(217, 119, 87, 0.24), rgba(16, 22, 36, 0.96) 52%, #090c14 100%)',
      }}
    >
      <div
        aria-hidden
        className="size-40 rounded-full blur-2xl transition-transform duration-700"
        style={{
          background: 'radial-gradient(circle, rgba(255, 214, 138, 0.75), rgba(193, 95, 60, 0.35), transparent 70%)',
          transform: `scale(${glowScale})`,
        }}
      />
      <Flame className="absolute size-14 text-[#e48b6d]" />
    </div>
  )
}
```

- [ ] **Step 2: Run lint & TypeScript build**

```powershell
cd frontend; npm run lint; npm run build
```

Expected: `oxlint` passes cleanly and `tsc -b && vite build` succeeds with zero warnings or errors.

- [ ] **Step 3: Commit Task 4**

```powershell
git add frontend/src/components/wakeup/WakeupCampfire.tsx; git commit -m "feat(frontend): add WakeupCampfire HUD and WebGL fallback"
```

---

### Task 5: `ServerWakeGate`, `App.tsx` Integration, and End-to-End Verification

**Files:**
- Create: `frontend/src/components/ServerWakeGate.tsx`
- Modify: `frontend/src/App.tsx:1-47`

**Interfaces:**
- Consumes:
  - `api.health` from `frontend/src/lib/api.ts`
  - `WakeupCampfire` (via `React.lazy`) from `frontend/src/components/wakeup/WakeupCampfire.tsx`
  - `wakeupModel.ts` (`PROBE_GRACE_MS`, `HEALTH_TIMEOUT_MS`, `PREVIEW_MIN_MS`, `IGNITED_DURATION_MS`, `STALL_THRESHOLD_MS`, `isWakeupPreview`, `nextPollDelayMs`, `WakePhase`)
- Produces:
  - `export function ServerWakeGate({ children }: { children: ReactNode })`

- [ ] **Step 1: Write `frontend/src/components/ServerWakeGate.tsx`**

```tsx
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { api } from '../lib/api'
import {
  HEALTH_TIMEOUT_MS,
  IGNITED_DURATION_MS,
  PREVIEW_MIN_MS,
  PROBE_GRACE_MS,
  STALL_THRESHOLD_MS,
  isWakeupPreview,
  nextPollDelayMs,
} from './wakeup/wakeupModel'
import type { WakePhase } from './wakeup/wakeupModel'

// Lazy-loaded so warm visits (<500ms) never download Three.js.
const WakeupCampfire = lazy(() =>
  import('./wakeup/WakeupCampfire').then((m) => ({ default: m.WakeupCampfire })),
)

export function ServerWakeGate({ children }: { children: ReactNode }) {
  const [preview] = useState(() =>
    typeof window !== 'undefined' ? isWakeupPreview(window.location.search) : false,
  )
  const [phase, setPhase] = useState<WakePhase>(() => (preview ? 'waking' : 'probing'))
  const [elapsedMs, setElapsedMs] = useState(0)
  const [checkingNow, setCheckingNow] = useState(false)

  const startedAtRef = useRef<number>(Date.now())
  const apiReadyRef = useRef(false)
  const previewHoldDoneRef = useRef(!preview)
  const mountedRef = useRef(true)
  const phaseRef = useRef<WakePhase>(phase)
  phaseRef.current = phase

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
    }
  }, [])

  const attemptCheck = useCallback(async (outerSignal?: AbortSignal): Promise<boolean> => {
    const controller = new AbortController()
    const onOuterAbort = () => controller.abort()
    outerSignal?.addEventListener('abort', onOuterAbort, { once: true })
    const timer = window.setTimeout(() => controller.abort(), HEALTH_TIMEOUT_MS)
    try {
      return await api.health(controller.signal)
    } finally {
      window.clearTimeout(timer)
      outerSignal?.removeEventListener('abort', onOuterAbort)
    }
  }, [])

  const tryFinish = useCallback(() => {
    if (!apiReadyRef.current || !previewHoldDoneRef.current) return
    const current = phaseRef.current
    if (current === 'probing') {
      phaseRef.current = 'ready'
      setPhase('ready')
      return
    }
    if (current === 'waking') {
      phaseRef.current = 'ignited'
      setPhase('ignited')
    }
  }, [])

  useEffect(() => {
    startedAtRef.current = Date.now()
    const controller = new AbortController()
    let pollTimer = 0
    let graceTimer = 0
    let previewTimer = 0

    if (!preview) {
      graceTimer = window.setTimeout(() => {
        if (!controller.signal.aborted && phaseRef.current === 'probing') {
          phaseRef.current = 'waking'
          setPhase('waking')
        }
      }, PROBE_GRACE_MS)
    } else {
      previewTimer = window.setTimeout(() => {
        previewHoldDoneRef.current = true
        tryFinish()
      }, PREVIEW_MIN_MS)
    }

    const poll = async () => {
      if (controller.signal.aborted || apiReadyRef.current) return
      const ok = await attemptCheck(controller.signal)
      if (controller.signal.aborted) return
      if (ok) {
        apiReadyRef.current = true
        tryFinish()
        return
      }
      const elapsed = Date.now() - startedAtRef.current
      pollTimer = window.setTimeout(poll, nextPollDelayMs(elapsed))
    }

    void poll()

    return () => {
      controller.abort()
      window.clearTimeout(pollTimer)
      window.clearTimeout(graceTimer)
      window.clearTimeout(previewTimer)
    }
  }, [attemptCheck, preview, tryFinish])

  useEffect(() => {
    if (phase !== 'waking') return
    const id = window.setInterval(() => {
      setElapsedMs(Date.now() - startedAtRef.current)
    }, 250)
    return () => window.clearInterval(id)
  }, [phase])

  useEffect(() => {
    if (phase !== 'ignited') return
    const id = window.setTimeout(() => {
      phaseRef.current = 'ready'
      setPhase('ready')
    }, IGNITED_DURATION_MS)
    return () => window.clearTimeout(id)
  }, [phase])

  const handleRetry = useCallback(async () => {
    if (checkingNow || apiReadyRef.current) return
    setCheckingNow(true)
    const ok = await attemptCheck()
    if (!mountedRef.current) return
    setCheckingNow(false)
    if (ok) {
      apiReadyRef.current = true
      tryFinish()
    }
  }, [attemptCheck, checkingNow, tryFinish])

  const handleSkipPreview = useCallback(() => {
    previewHoldDoneRef.current = true
    if (apiReadyRef.current) {
      phaseRef.current = 'ready'
      setPhase('ready')
    }
  }, [])

  if (phase === 'ready') return <>{children}</>
  if (phase === 'probing') return <div className="fixed inset-0 bg-canvas" aria-busy="true" />

  return (
    <Suspense fallback={<ChunkLoadingFallback />}>
      <WakeupCampfire
        phase={phase}
        elapsedMs={elapsedMs}
        stalled={elapsedMs >= STALL_THRESHOLD_MS}
        checkingNow={checkingNow}
        preview={preview}
        onRetry={() => void handleRetry()}
        onSkipPreview={handleSkipPreview}
      />
    </Suspense>
  )
}

function ChunkLoadingFallback() {
  return (
    <div className="fixed inset-0 z-50 grid place-items-end justify-center bg-[#0b0e16] p-5 text-[#f4f3ee] sm:p-8">
      <div className="w-full max-w-md rounded-2xl border border-[#d97757]/25 bg-[#1f1e1d]/75 p-4 backdrop-blur-md sm:p-5">
        <div className="flex items-center gap-2.5">
          <span className="size-2.5 animate-pulse-dot rounded-full bg-[#d97757]" />
          <span className="display text-lg font-semibold">Firing up the engine…</span>
        </div>
      </div>
    </div>
  )
}
```

- [ ] **Step 2: Wire `ServerWakeGate` into `frontend/src/App.tsx`**

Update `frontend/src/App.tsx`:

```tsx
import { useQueryClient } from '@tanstack/react-query'
import { lazy, useEffect, useState } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import { Layout } from './components/Layout'
import { ServerWakeGate } from './components/ServerWakeGate'
import { auth } from './lib/api'
import { Login } from './pages/Login'

// Each page is its own chunk, so the first load only downloads the page being opened.
const Dashboard = lazy(() => import('./pages/Dashboard').then((m) => ({ default: m.Dashboard })))
const Queue = lazy(() => import('./pages/Queue').then((m) => ({ default: m.Queue })))
const Review = lazy(() => import('./pages/Review').then((m) => ({ default: m.Review })))
const Settings = lazy(() => import('./pages/Settings').then((m) => ({ default: m.Settings })))
const Sources = lazy(() => import('./pages/Sources').then((m) => ({ default: m.Sources })))
const Stories = lazy(() => import('./pages/Stories').then((m) => ({ default: m.Stories })))

export default function App() {
  const qc = useQueryClient()
  const [signedIn, setSignedIn] = useState(Boolean(auth.token))

  useEffect(() => {
    const onLogout = () => setSignedIn(false)
    window.addEventListener('newsai:logout', onLogout)
    return () => window.removeEventListener('newsai:logout', onLogout)
  }, [])

  const logout = () => {
    auth.set(null)
    qc.clear()
    setSignedIn(false)
  }

  return (
    <ServerWakeGate>
      {!signedIn ? (
        <Login onLogin={() => setSignedIn(true)} />
      ) : (
        <Routes>
          <Route element={<Layout onLogout={logout} />}>
            <Route index element={<Dashboard />} />
            <Route path="queue" element={<Queue />} />
            <Route path="review/:id" element={<Review />} />
            <Route path="stories" element={<Stories />} />
            <Route path="sources" element={<Sources />} />
            <Route path="settings" element={<Settings />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
        </Routes>
      )}
    </ServerWakeGate>
  )
}
```

- [ ] **Step 3: Run unit tests, lint, and production build + inspect Vite chunks**

```powershell
cd frontend; npm test; npm run lint; npm run build; Get-ChildItem dist/assets
```

Expected:
- `npm test` PASS
- `npm run lint` PASS
- `npm run build` PASS
- `dist/assets/` emits a dedicated async chunk containing `WakeupCampfire` / `three` separate from the entry `index-*.js` chunk.

- [ ] **Step 4: Live browser verification (warm skip, `?wakeup=1` preview, simulated cold start -> Dashboard)**

Start the Vite dev server (or preview server + local mock/backend) and verify in the browser:
1. Warm `/api/health` (`<500ms`): loads Login / Dashboard directly without requesting the `WakeupCampfire` / `three` chunk.
2. `/?wakeup=1`: renders the Three.js twilight pine clearing & campfire canvas with zero console/WebGL errors, stokes sparks on click, progresses through staged labels, and transitions into Login / Dashboard after the preview sequence (or immediately on **Skip preview**).
3. Simulated Render cold start (e.g. intercepting `/api/health` to return `502` / delay for 4s then `200 {"ok": true}`): confirms `WakeupCampfire` appears after `500ms`, zero `/api/dashboard` calls fire before health passes, and once `200 {"ok": true}` arrives, the campfire surges (`"Engine lit — opening desk"`) and hands off cleanly to Dashboard (with signed-in token) or Login.

- [ ] **Step 5: Commit Task 5**

```powershell
git add frontend/src/components/ServerWakeGate.tsx frontend/src/App.tsx; git commit -m "feat(frontend): gate app boot with Three.js campfire wake-up screen"
```
