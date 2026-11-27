# Three.js Campfire Server Wake-Up Design

**Date:** 2026-11-27  
**Project:** NewsAI (`frontend/` + `backend/app/main.py`)  
**Status:** Draft for user review

---

## 1. Problem & Goal

NewsAI's API (`newsai-api` in `render.yaml`) runs on Render's free web tier, which sleeps when idle and takes roughly 30–50 seconds to wake on the first request. Currently, opening the React app while signed in immediately mounts `Layout` and `Dashboard`, firing API queries (`api.dashboard()`, `api.articles()`) that hang on skeletons or fail after limited retries; opening while signed out leaves the user waiting on `Login` submission while the container boots.

Goal: add a smart cold-start gate that probes `GET /api/health` on launch. Warm servers (`< 500ms`) enter the app with zero delay and without downloading Three.js. Cold servers reveal an atmospheric, full-screen Three.js scene — lighting a campfire in twilight pine woods as the engine fires up — then smoothly hand off to the Dashboard (or Login if signed out) once the API is ready.

---

## 2. Architecture & File Layout

```text
frontend/src/
  App.tsx                                  # Wraps Login / Routes inside <ServerWakeGate>
  lib/
    api.ts                                 # Adds api.health(signal?)
  components/
    ServerWakeGate.tsx                     # Zero-Three probe gate + lazy loader for WakeupCampfire
    wakeup/
      wakeupModel.ts                       # Pure state/stage/timer math + unit-testable helpers
      wakeupModel.test.ts                  # Node unit tests for stage progression & state rules
      CampfireWorld.ts                     # Imperative Three.js WebGL scene + disposal
      WakeupCampfire.tsx                   # Fullscreen Three.js host, WebGL fallback, editorial HUD
```

### Dependencies

- Add `three` (runtime) and `@types/three` (devDependency) to `frontend/package.json`.
- Use imperative `three` directly rather than `@react-three/fiber` to avoid React `19.3.1` reconciler compatibility friction, minimize bundle size, and keep Three.js in a separate async Vite chunk loaded only on cold starts or `?wakeup=1`.
- Ensure all new TypeScript obeys `frontend/tsconfig.app.json` (`erasableSyntaxOnly`, `verbatimModuleSyntax`, `noUnusedLocals`, `noUnusedParameters`) and `frontend/.oxlintrc.json`.

---

## 3. Health Probe & Cold-Start State Machine

### 3.1 `api.health(signal?: AbortSignal): Promise<boolean>` (`frontend/src/lib/api.ts`)

- Sends `GET ${BASE}/api/health` with `cache: 'no-store'` and optional `AbortSignal`.
- Never triggers `newsai:logout` and never throws on waking-up network/proxy errors.
- Returns `true` strictly when `res.ok` and parsed JSON contains `ok === true`.
- Returns `false` on HTTP `5xx` (such as Render edge `502`/`503`/`504` responses without CORS headers), network failures, invalid JSON, or request aborts.

### 3.2 `ServerWakeGate` (`frontend/src/components/ServerWakeGate.tsx`)

Wraps the authenticated/login view inside `App.tsx` (inside `BrowserRouter` and `QueryClientProvider` from `main.tsx`). While the gate is not `'ready'`, `Login`, `Layout`, and `Dashboard` do not mount, preventing premature API calls against a sleeping container.

#### Phases

1. **`'probing'` (0 to `500ms`)**
   - Starts health polling immediately (`12_000ms` per-attempt timeout; `2_500ms` delay between failed attempts, switching to `5_000ms` after `90_000ms` elapsed).
   - Renders an empty `bg-canvas` surface during the first `500ms` so warm loads never flash.
   - If `api.health()` returns `true` within `500ms` and `?wakeup=1` is not set, transitions directly to `'ready'`.
   - When the `500ms` timer expires without readiness (or immediately if `?wakeup=1` is set), transitions to `'waking'` and dynamically imports `WakeupCampfire` via `React.lazy`, showing a lightweight dark-twilight fallback card (`"Firing up the engine…"`) while the Three.js chunk downloads.
2. **`'waking'`**
   - Displays the Three.js woods campfire scene and status HUD while `api.health()` keeps polling.
   - Tracks `elapsedMs` (updated smoothly for stage labels and timer display) and sets `stalled = true` once `elapsedMs >= 90_000`.
   - Exposes `retryNow()` so clicking **Retry now** runs an immediate out-of-band `api.health()` check instead of waiting for the next timer interval.
   - In preview mode (`?wakeup=1`), holds `'waking'` for at least `6_500ms` so all ignition stages are observable even against a fast local API, while still requiring a passing `api.health()` before exiting. Clicking **Skip preview** clears the `6_500ms` hold: if `api.health()` has already succeeded it exits immediately, otherwise it enters `'ignited'` as soon as `/api/health` returns `true`.
3. **`'ignited'` (`750ms`)**
   - Triggered when `api.health()` returns `true` (and the `6_500ms` preview floor is met if `?wakeup=1`).
   - Surges the campfire to full intensity (`1.0`) and cross-fades the overlay out over `750ms`, then transitions to `'ready'`.
4. **`'ready'`**
   - Unmounts `WakeupCampfire` (triggering full WebGL disposal) and renders `App`'s children: `Login` when signed out, or `Layout` + `Dashboard` (or the requested route) when signed in.

---

## 4. Three.js Woods Campfire Scene (`CampfireWorld.ts`)

### 4.1 Environment & Geometry

- **Palette & Lighting Atmosphere:** Always renders a stylized twilight-to-night woodland clearing regardless of light/dark UI theme, using warm terracotta/amber fire hues aligned with NewsAI's accent palette (`#c15f3c` / `#d97757` / `#ffd68a`).
- **Sky & Fog:** Inverted sky dome with a vertical twilight-to-midnight shader gradient (`#1e2740` horizon glow to `#090c14` zenith), faint procedural twinkling star points in the upper hemisphere, and `THREE.FogExp2` blending distant silhouettes cleanly.
- **Terrain:** Low-poly displaced circular forest clearing (`PlaneGeometry` / radial ring with subtle height noise) keeping a flat central hearth pad and gentle undulating woodland rim.
- **Pine Forest Ring:** Procedurally placed ring of 28–36 low-poly evergreen trees around the clearing (tapered trunks + 3–4 stacked faceted cone tiers with seeded variations in scale, tilt, and dark spruce-slate hues), plus scattered low-poly mossy rocks along the clearing edge.
- **Campfire Hearth:** Ring of faceted hearth stones surrounding a crossed teepee/star stack of split logs and a glowing ember bed (`MeshStandardMaterial` whose emissive color/intensity tracks ignition progress).

### 4.2 Flame, Smoke & Particle Systems

- **Procedural Flame:** Multi-layered animated flame cones / crossed billboards driven by a custom GLSL shader (`uTime`, `uIntensity`, `uBoost`) combining vertical upward noise scroll, taper turbulence, and color ramping (deep clay `#c15f3c` → orange `#f08a38` → gold core `#ffe39f`) with additive blending.
- **Dynamic Firelight:** Warm flickering `PointLight` positioned just above the logs (intensity + subtle XYZ jitter modulated by layered sine waves and `uIntensity`), casting warm pools of light across the stones, logs, and inner pine ring, paired with cool dim hemisphere ambient light (`#2b3856` sky / `#111318` ground) so the woods stay legible even at `intensity = 0`.
- **Fixed-Size Particle Pools (`BufferGeometry` + `Points`):**
  - **Sparks / Embers:** ~140 upward-drifting glowing particles with spiral curl turbulence, fade-out near top, and burst injection on click/tap.
  - **Kindling Smoke:** Soft translucent particles drifting gently upward, strongest during early ignition (`0.05–0.45`) and thinning as the fire catches cleanly.
  - **Forest Fireflies:** Subtle slow-drifting warm/cool points hovering near the outer tree line.

### 4.3 Staged Ignition Curve (`wakeupModel.ts`)

Intensity smoothly interpolates toward a target derived from `elapsedMs` and gate phase:

| Stage | Elapsed / Trigger | Intensity | Label | Visual Feel |
| --- | --- | --- | --- | --- |
| `0` — Sparking | `0 – 4s` | `0.12 → 0.28` | `Striking sparks in the cold` | Faint ember pulse, soft smoke wisps, small initial sparks |
| `1` — Kindling | `4 – 14s` | `0.28 → 0.55` | `Kindling catching` | Low flickering flame begins warming hearth stones |
| `2` — Building | `14 – 32s` | `0.55 → 0.80` | `Warming the clearing` | Steady campfire illuminates surrounding pines and logs |
| `3` — Full Blaze | `32s+` (before ready) | `0.80 → 0.88` | `Holding steady — waiting on engine` | Full warm fire & lively ember stream while container finishes boot |
| `4` — Ignited | `phase === 'ignited'` | `1.00` (surge) | `Engine lit — opening desk` | Bright flare + upward ember burst into smooth fade-out |

If `stalled` (`>= 90s`), visual intensity settles calmly around `0.58` so the scene remains soothing rather than frantic while showing the **Retry now** action.

### 4.4 Interactivity, Accessibility & Fallbacks

- **Pointer Parallax:** Subtle damped camera look/position offset from pointer coordinates; zero jarring camera jumps.
- **Click/Tap to Stoke:** Pointer down/click anywhere on the canvas triggers `stoke()`, adding a transient `boost` flare (`+0.35` decaying over ~0.9s) and launching a burst of upward sparks.
- **Reduced Motion:** Honors `window.matchMedia('(prefers-reduced-motion: reduce)')` by disabling camera sway and slowing flame/particle updates to a calm, minimal glow.
- **WebGL Failure Fallback:** If WebGL initialization throws or returns no context, `WakeupCampfire` catches the error cleanly and renders a calm dark woodland SVG/CSS ember card with the same HUD status, stage progress, and retry controls.
- **Clean Disposal:** Tracks `ResizeObserver`, animation frame ID, pointer listeners, geometries, materials, textures, and calls `renderer.dispose()` on unmount.

---

## 5. Editorial HUD Overlay (`WakeupCampfire.tsx`)

- Full-viewport overlay (`fixed inset-0 z-50 overflow-hidden bg-[#0b0e16]`) with `pointer-events-none` on HUD layout wrappers and `pointer-events-auto` only on interactive buttons.
- **Top header:** Subtle NewsAI emblem (`N` badge + `NewsAI · Editor's desk` mono caption) and an ephemeral `"Click anywhere to stoke the fire"` hint that fades away after the first click. In `?wakeup=1` preview mode, also displays a compact **Preview mode** badge and **Skip preview** button.
- **Bottom status card:** Translucent warm-charcoal glass panel (`bg-[#1f1e1d]/75 border-[#d97757]/25 text-[#f4f3ee] backdrop-blur-md`) with explicit twilight-safe foreground colors (`#f4f3ee` / `#c2beb2`) so contrast stays crisp regardless of the user's light/dark theme setting, styled with `Bricolage Grotesque` (`display`) and `JetBrains Mono` (`font-mono`):
  - Pulsing ember indicator (`#d97757`, turns `#7bc29a` on `'ignited'`).
  - Headline: `"Firing up the engine…"` (or `"Engine lit — opening desk"` on `'ignited'`).
  - Live stage label + formatted elapsed timer (`00:18`).
  - **Stalled state (`>= 90s`):** Appends a calm note (`"Taking longer than usual — cold starts on free hosting can take up to a minute or the API may be offline."`) and a **Retry now** button (`loading` indicator while an immediate check is in flight).

---

## 6. Verification Plan

1. **Unit tests (`wakeupModel.test.ts`):** Run with Node 22 native test runner (`node --test src/components/wakeup/wakeupModel.test.ts`) covering elapsed formatting, ignition stage thresholds, intensity progression, stalled transition (`90_000ms`), and `?wakeup=1` flag parsing.
2. **Static checks (matching `.github/workflows/ci.yml`):**
   - `npm run lint` (`oxlint`)
   - `npm run build` (`tsc -b && vite build`), confirming clean TypeScript compilation and verifying Three.js is emitted in a separate lazy chunk rather than the main entry bundle.
3. **Browser end-to-end checks:**
   - **Warm API:** Verify `< 500ms` `/api/health` skips the campfire with zero visible flash and loads `Login` / `Dashboard` directly without downloading the Three.js chunk.
   - **Cold-start simulation:** Intercept `/api/health` to fail/delay for ~5s then return `200 {"ok": true}`; verify the Three.js canvas renders with zero console/WebGL errors, `/api/dashboard` does not fire prematurely while waking, clicking stokes sparks, and once `/api/health` succeeds the scene surges and transitions cleanly to `Dashboard` (or `Login`).
   - **Preview & Stall states:** Verify `?wakeup=1` plays the staged ignition and transitions cleanly, and verify stalled `>= 90s` / **Retry now** behavior.
