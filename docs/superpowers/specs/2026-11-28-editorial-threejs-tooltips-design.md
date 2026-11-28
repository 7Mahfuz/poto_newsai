# Editorial Tooltips & Lazy Three.js Shader Aura Design

**Date:** 2026-11-28  
**Project:** NewsAI (`frontend/`)  
**Status:** Draft for user review

---

## 1. Problem & Goal

Interactive controls across NewsAI—sidebar and mobile navigation items, header actions, toolbar tabs, toggles, selects, and page buttons—currently either lack explanatory tooltips or rely on ~35 plain browser `title="..."` attributes. Native `title` tooltips suffer from slow OS delays, inconsistent styling, no keyboard focus display, no support on disabled `<button>` elements, and no visual hierarchy.

**Goal:** Build a cohesive, accessible editorial tooltip system matching NewsAI's ivory-paper / charcoal-ink aesthetic (`bg-panel`, `border-line`, clay accent `#c15f3c` / `#d97757`, `motion/react` springs), covering all interactive controls (buttons, menus, header actions, tabs, toggles, selects, action links) and replacing every existing native `title="..."` attribute in `frontend/src` so zero browser-default tooltips remain. For featured hero and AI actions, add a **single shared, lazy-loaded Three.js WebGL shader aura & micro-spark canvas** that renders around the open tooltip without loading `three` on the initial bundle.

---

## 2. Architecture & File Layout

```text
frontend/src/
  main.tsx                               # Wraps ConfirmProvider + App inside <TooltipProvider>
  lib/
    tooltipModel.ts                      # Pure timing state, anchor placement math, disabled-reason resolution
  components/
    Tooltip.tsx                          # TooltipProvider, Tip wrapper, Top-Layer TooltipViewport portal
    TooltipAuraCanvas.tsx                # Lazy-loaded React wrapper for the shared WebGL aura canvas
    tooltipAuraScene.ts                  # Imperative Three.js shader halo + micro-spark particles + disposal
    ui.tsx                               # Adds optional `tip` prop to Button/Toggle; upgrades OriginalityMeter
  ...                                    # Layout, ThemeToggle, RunButton, DraftJobs, NewsScan, pages
frontend/tests/
  tooltipModel.test.ts                   # Node unit tests for placement, clamping, flipping, and state rules
```

### Key Technical Decisions

1. **Singleton Provider (`TooltipProvider`):**
   - Mounted once inside `<ThemeProvider>` in `frontend/src/main.tsx`, wrapping `<ConfirmProvider>` and `<App />`.
   - Manages at most **one active tooltip** at any time, enabling smooth `0ms` warm-scrubbing across neighboring menu items, tabs, and toolbars instead of popping multiple tooltips.
2. **Top-Layer Modal Support (`popover="manual"`):**
   - NewsAI uses native `<dialog>.showModal()` modals (`ConfirmDialog`, `WriteDialog`, `ComposeDialog`, `SourceListDialog`), which sit in the browser Top Layer above any normal `z-index` portal on `document.body`.
   - `TooltipViewport` mounts its portal container with `popover="manual"` and calls `showPopover()` / `hidePopover()` (re-promoting on open so it always stacks *above* the currently open `<dialog>`), with `pointer-events-none` so it never intercepts clicks or focus.
   - Falls back cleanly to a `fixed z-[70]` portal on environments without `HTMLElement.prototype.showPopover`.
3. **Disabled Controls:**
   - Browsers suppress pointer events on `<button disabled>`. When `<Button disabled tip={...}>` or `<Tip>` wraps a disabled trigger, an inline trigger wrapper captures `onPointerEnter` / `onPointerLeave` / `onFocus` / `onBlur` so hovering or focusing a disabled button still explains *why* it is locked (e.g., `"Headline and body are required"`, `"Type at least 2 characters"`).
4. **TypeScript & Linter Compliance:**
   - Obeys `frontend/tsconfig.app.json` (`erasableSyntaxOnly`, `verbatimModuleSyntax`, `noUnusedLocals`, `noUnusedParameters`) and `frontend/.oxlintrc.json` (`react/only-export-components`), keeping non-component logic in `.ts` modules separate from `.tsx` components.

---

## 3. Interaction Timing, Placement & Accessibility (`tooltipModel.ts`)

### 3.1 Timing State Machine

| Transition | Delay | Behavior |
| --- | --- | --- |
| Cold hover (`idle` → `open`) | `280ms` | Prevents flicker while casually moving the cursor across the page |
| Warm scrub (open or within `400ms` of close → new target) | `0ms` | Instant switch between adjacent nav links, tabs, or toolbar buttons |
| Pointer leave | `100ms` | Brief grace period before closing |
| Keyboard `focus-visible` | `80ms` | Opens cleanly for keyboard navigation |
| `pointerdown` / `Escape` / `scroll` / route change | `0ms` | Immediately dismisses tooltip |
| Touch tap (`pointerType === 'touch'`) | Ignored | Avoids stuck hover cards on touch devices |

### 3.2 Anchor Placement & Auto-Flip (`computeTooltipPosition`)

Pure helper in `tooltipModel.ts`:
- Inputs: trigger `DOMRect`, tooltip measured `{ width, height }`, viewport `{ width, height }`, preferred `side` (`'top' | 'bottom' | 'left' | 'right' | 'auto'`), offset (`10px`), viewport margin (`12px`).
- Default `'auto'` priority: prefers `'top'` (or `'right'` for vertical sidebar items), automatically flips to the opposite side if the preferred side overflows the viewport edge, and falls back to whichever axis has the largest clearance.
- Clamps `x` and `y` within `[margin, viewport - size - margin]` and returns exact caret offset (`caretOffsetPx`) relative to the card so the directional caret stays aligned to the trigger center even near screen corners.

### 3.3 Accessibility & Zero Native `title`

- Attaches `aria-describedby={tooltipId}` to the active trigger element while open (preserving `aria-label` on icon-only controls).
- Removes all native `title="..."` attributes across `frontend/src` (retaining `aria-label` wherever needed), preventing duplicate OS tooltips.

---

## 4. Visual Design & Lazy Three.js Shader Aura

### 4.1 Rich Editorial Card (`Tooltip.tsx`)

Every tooltip renders a crisp two-part editorial card (`max-w-[280px]`):
- **Surface:** `rounded-xl border border-line bg-panel/95 px-3 py-2 shadow-[0_14px_34px_-12px_rgba(0,0,0,0.32)] backdrop-blur-md` (respects `data-theme="light" | "dark"` automatically).
- **Header row:**
  - Optional leading glyph (`Sparkles` on `effect="ai"` or accent dot on `effect="hero"`).
  - Concise bold action title (`text-[12.5px] font-medium leading-snug text-ink`).
  - Optional right-aligned keyboard shortcut badge (`<kbd className="rounded border border-line bg-panel-2 px-1.5 py-0.5 font-mono text-[10px] text-muted">`).
- **Description row:**
  - Plain-language `"what it does"` summary (`mt-0.5 text-[12px] leading-snug text-muted`).
  - Optional disabled/locked explanation line in `text-accent` when the target is disabled or blocked.
- **Caret & featured accent:**
  - Rotated `6px` square caret matching `bg-panel` and `border-line`.
  - Featured (`ai` / `hero`) cards include a subtle `2px` top gradient hairline (`var(--c-accent)` or `var(--c-info)`).
- **Motion (`motion/react`):**
  - Initial `4px` offset toward the trigger + `scale: 0.96`, `opacity: 0`, springing/easing in over `140ms`; switching triggers while already open smoothly animates coordinates (`layout` / spring transform).
  - Under `prefers-reduced-motion: reduce`, spatial travel disables in favor of an instant opacity fade.

### 4.2 Lazy Shared Three.js Shader Aura (`TooltipAuraCanvas.tsx` + `tooltipAuraScene.ts`)

- **Lazy loading:** `TooltipAuraCanvas` is imported via `React.lazy` only when `active.effect === 'ai' || active.effect === 'hero'`. Standard menus, buttons, and controls never download `three`.
- **Single shared WebGL context:**
  - One transparent full-viewport `<canvas>` (`WebGLRenderer({ alpha: true, antialias: true, powerPreference: 'low-power' })`) sits inside `TooltipViewport` directly behind the HTML card, keeping card typography razor-sharp.
  - Pixel ratio is capped at `Math.min(window.devicePixelRatio || 1, 2)`.
- **Zero idle cost:**
  - The `requestAnimationFrame` loop runs **only while a featured tooltip is open** (plus a `220ms` opacity fade-out tail) and cancels itself immediately when idle.
- **Shader & particle effect (`tooltipAuraScene.ts`):**
  - **Custom GLSL halo quad:** Tracks the active tooltip's screen bounding box (`uBox = vec4(centerX, centerY, halfW, halfH)`) and renders a soft, breathing signed-distance glow halo hugging the card's rounded perimeter.
    - `ai` / `hero` warm tone: terracotta `#c15f3c` (light) / `#d97757` (dark) shifting toward warm amber `#ffe39f` along the upper rim.
    - `info` accent tone (e.g., `Search` / `WritingPill`): crisp press-ink `#2f6fa8` / `#7fb2e5`.
  - **Micro-spark particle pool (`Points` + `BufferGeometry`):** Fixed pool of 28 tiny glowing sparks drifting gently upward around the active tooltip box perimeter and wrapping cleanly, echoing NewsAI's editorial fire/hyperdrive motif without obscuring text.
- **Fallbacks & clean disposal:**
  - Honors `prefers-reduced-motion: reduce` (skips WebGL loop and uses a subtle static CSS radial glow behind the card).
  - Wraps WebGL initialization in `try / catch`; if WebGL is unavailable, renders the same soft CSS radial aura without throwing.
  - Tracks `ResizeObserver`, animation frame ID, geometries, materials, and calls `renderer.dispose()` on unmount.

---

## 5. Coverage Map & `Button` / `Toggle` API

### 5.1 Declarative API

```ts
export type TooltipEffect = 'default' | 'ai' | 'hero'
export type TooltipTone = 'accent' | 'info'
export type TooltipSide = 'top' | 'bottom' | 'left' | 'right' | 'auto'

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
```

- `<Tip tip={TipProp} disabled={boolean} className?: string>{children}</Tip>`: Attaches handlers + `aria-describedby` to a single React element (or wraps disabled elements so hover/focus events fire).
- `<Button tip={TipProp} ...>` and `<Toggle tip={TipProp} ...>` in `frontend/src/components/ui.tsx` forward directly to `<Tip>` so pages stay concise.

### 5.2 Complete UI Coverage Scope

**Rule:** Cover all interactive menus, header actions, buttons, icon buttons, tabs, toggles, selects, and action links—plus upgrade every existing native `title="..."` attribute in `frontend/src`. Leave un-titled passive text/cards (like long article headline cards) clean.

| Area | Controls & Upgraded Native `title`s | Featured Three.js (`effect`) |
| --- | --- | --- |
| **Shell (`Layout.tsx`, `ThemeToggle.tsx`, `RunButton.tsx`, `DraftJobs.tsx`)** | All 7 sidebar/mobile nav links (`Dashboard`, `Review queue` + live counts, `Stories`, `From transcript`, `Sources`, `Potomac24 news`, `Settings`), `Sign out`, mobile `Open menu` / `Close menu`, `Search` (`Ctrl K`), `WritingPill`, `ThemeToggle` (`Light`/`Dark`/`System`), `RunButton`, `DraftJobsPanel` (`Clear finished`, `Review draft`, `Try again`, `Dismiss`) | `hero`: `RunButton`, `Search` (`Ctrl K`); `ai`: `WritingPill` |
| **Auth, Wakeup & Dialogs (`Login.tsx`, `WakeupHyperdrive.tsx`, `ErrorBoundary.tsx`, `ConfirmDialog.tsx`)** | `Sign in`, `Skip preview`, `Retry now`, `Try again`, `Reload app`, `ConfirmDialog` actions (`Cancel` / `Alternative` / `Confirm`) | `hero`: `Login` `Sign in`, `WakeupHyperdrive` `Retry now` |
| **Dashboard (`Dashboard.tsx`)** | `Start reviewing`, `RunButton`, `RunIssues` expand/collapse toggle, `Manage` sources link | `hero`: `RunButton` |
| **Review Queue (`Queue.tsx`)** | Status tabs (`In review`, `Approved`, `Published`, `Rejected`, `All`), `Clear search` (`X`), topic filter chips (`All topics` + categories), `Previous` / `Next` buttons, `Show all topics`, plus upgraded `OriginalityMeter` and source-dot `title`s | `hero`: `RunButton` |
| **Review Desk (`Review.tsx`)** | `Review queue` back link, `TopicPicker`, `Edit text`, `Cancel`, `Save changes` (disabled reason), `Approve` / `Reject` / `Mark as published` / `Move back to review` / `Delete`, `Copy Markdown` / `JSON` / `PDF`, `Style` select, `Rewrite draft`, `Suggest headlines` + headline idea buttons, 5 quick-edit buttons (`Shorter`, `Longer`, `Simpler`, `More formal`, `Tighten`), `Checks` `Re-run` / `Re-run checks now`, `ImagePicker` search + image candidates (credit + license + reference warning), `Good draft` / `Poor draft`, `Save note`, `SourceCard` `Fact sheet` toggle, plus `"No source cited"` & `OriginalityMeter` `title`s | `ai`: `Rewrite draft`, `Suggest headlines`, 5 quick-edit polish buttons, `Checks` `Re-run` / `Re-run checks now`, `ImagePicker` search |
| **Stories (`Stories.tsx`)** | `Time window` & `Minimum outlets` selects, story headline/expand toggle (`Show N articles`), `Write an update`, `Open update draft` / `Open draft`, `Write draft`, `Ignore` / `Restore` story, `Tick all` / `Untick all`, article pick checkboxes & `no text yet` reason, `SelectionBar` (`Clear`, `Build article with AI`), `ComposeDialog` (`Close`, remove `X`, `Style`, `Cancel`, `Write article`, truncated titles) | `ai`: `Write an update`, `Write draft`, `Build article with AI`, `Write article` |
| **From Transcript (`Transcript.tsx`)** | `Start over`, `Open file`, suggestion `+` chips, `Add photos`, `Make lead photo` (`Star`), `Remove photo` (`X`), photo `Try again`, `Style` select, `Write the story` (with blocker reason when disabled), truncated photo filename `title` | `hero`: `Write the story` |
| **Sources & NewsScan (`Sources.tsx`, `NewsScan.tsx`)** | `Add source`, source row edit trigger, `Pause/Resume` `<Toggle>`, `Test source`, `Save changes` / `Add source`, `Delete`, `Close`, suggested source cards, `last_error` `title`; inside `NewsScan`: mode tabs, `Get latest news`/`Refresh`, kind tabs, `OrgChip` filters, timeline year/month collapse headers, article pick checkbox, `Write a story from this`, `Combine with other articles` / `Add to this story`, `Open original`, `Try again`, `PickBar` (`Clear`, `Write a story`), `WriteDialog` (`Close`, remove `X`, `Style`, `Cancel`, `Write story`), `scanned` timestamp & `KindBadge` `title`s | `hero`: `Get latest news`/`Refresh`; `ai`: `Write a story from this`, `Write a story`, `Write story` |
| **Potomac24 (`Potomac24.tsx`, `Potomac24SourceList.tsx`)** | `Source list`, `Behind the scenes` toggle, list/status `FilterChip`s, `Follow working feeds`, `Gaps & costs report (.docx)` link, `CapabilityMatrix` headers `<th>` & cell buttons & `Close`, `OrgCard` external links & `Test` / `Follow` / `Following` / `Hide preview`, `SourceListDialog` toolbar (`Add organization`, `Import spreadsheet`, `Re-check now`, `Download CSV`, `Reset to original`, `Close`), status/list chips, `Clear filters`, `Test or follow`, `Edit`, `Remove`, `Back`, `Cancel`, `Save changes`, plus upgraded health/checked-date/origin `title`s | `hero`: `RunButton` (when visible) |
| **Settings (`Settings.tsx`)** | Prompt category tabs, `History`, `Reset`, `Save as v{n}`, `Load` historical version | — |

---

## 6. Verification Plan

1. **Unit tests (`frontend/tests/tooltipModel.test.ts`):** Run `npm test` (`node --test tests/*.test.ts`) covering placement priority, viewport edge flipping, coordinate clamping, caret alignment, warm-scrub window timing, and disabled-reason precedence.
2. **Static & zero-native-`title` checks:**
   - Verify no remaining DOM `title=` attributes exist on HTML elements or standard button/link components in `frontend/src` (component heading props such as `<PageHeader title=...>` and `<Empty title=...>` are excluded).
   - Run `npm run lint` (`oxlint`) and `npm run build` (`tsc -b && vite build`), confirming clean types and verifying `TooltipAuraCanvas` / `three` is emitted in an async chunk rather than the main bundle.
3. **Browser end-to-end verification:**
   - Verify cold hover delay, `0ms` warm scrub across sidebar navigation & toolbar tabs, and keyboard `focus-visible` tooltips in both light and dark themes.
   - Verify disabled-button tooltips (`Save changes`, `ImagePicker` search, `Write the story`, `RunButton` when disabled/running) display cleanly.
   - Verify tooltips render *above* open `<dialog>` modals (`WriteDialog`, `ComposeDialog`, `SourceListDialog`, `ConfirmDialog`).
   - Verify hovering a `hero` / `ai` button lazily loads the Three.js chunk, renders the shader aura + drifting sparks with zero WebGL console errors, pauses animation cleanly at idle, and degrades safely when `prefers-reduced-motion` is enabled.
