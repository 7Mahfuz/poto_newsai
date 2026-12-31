import { useLayoutEffect, useRef } from 'react'
import type { CSSProperties, Ref } from 'react'
import { fontById, SIZES } from './templates'
import type { BorderId, CardData, CardSize, Template } from './templates'

export interface CardLook {
  size: CardSize
  /** A font id, or '' for the template's own. */
  font: string
  /** A border, or '' for the template's own. */
  border: BorderId | ''
  /** A colour, or '' for the template's own. */
  accent: string
}

export function resolveLook(t: Template, look: CardLook) {
  return {
    head: fontById(look.font || t.font),
    body: fontById(t.bodyFont),
    border: look.border || t.border,
    accent: look.accent || t.accent,
  }
}

/**
 * Fit every headline in the card to its space: the biggest size (data-max down to data-min, in px) at which the
 * words don't run out of their box. Returns false when even the smallest size doesn't fit.
 */
export function fitHeadlines(root: HTMLElement | null): boolean {
  if (!root) return true
  let ok = true
  root.querySelectorAll<HTMLElement>('[data-fit-box]').forEach((box) => {
    const text = box.querySelector<HTMLElement>('[data-fit-text]')
    if (!text) return
    const max = Number(box.dataset.max) || 60
    const min = Number(box.dataset.min) || 20
    const fits = () => text.scrollHeight <= box.clientHeight + 1 && text.scrollWidth <= box.clientWidth + 1
    // Binary search on whole pixels: about 6 layouts per headline.
    let lo = min
    let hi = max
    let best = min
    while (lo <= hi) {
      const mid = Math.floor((lo + hi) / 2)
      text.style.fontSize = `${mid}px`
      if (fits()) {
        best = mid
        lo = mid + 1
      } else hi = mid - 1
    }
    text.style.fontSize = `${best}px`
    if (!fits()) ok = false
  })
  return ok
}

/** The border drawn over (or around) the layout. */
function Frame({ border, accent, frame, u }: { border: BorderId; accent: string; frame: string; u: number }) {
  const r = (n: number) => Math.round(n * u)
  const over: CSSProperties = { position: 'absolute', pointerEvents: 'none', boxSizing: 'border-box' }
  if (border === 'thin') return <div style={{ ...over, inset: r(3), border: `${Math.max(2, r(0.3))}px solid ${frame}` }} />
  if (border === 'double') return <div style={{ ...over, inset: r(2.4), border: `${Math.max(6, r(1))}px double ${frame}` }} />
  if (border === 'thick') return <div style={{ ...over, inset: 0, border: `${r(2.2)}px solid ${accent}` }} />
  if (border === 'corners') {
    const len = r(8)
    const w = Math.max(3, r(0.7))
    const at = r(3.2)
    const line = `${w}px solid ${accent}`
    return (
      <>
        <div style={{ ...over, left: at, top: at, width: len, height: len, borderLeft: line, borderTop: line }} />
        <div style={{ ...over, right: at, top: at, width: len, height: len, borderRight: line, borderTop: line }} />
        <div style={{ ...over, left: at, bottom: at, width: len, height: len, borderLeft: line, borderBottom: line }} />
        <div style={{ ...over, right: at, bottom: at, width: len, height: len, borderRight: line, borderBottom: line }} />
      </>
    )
  }
  return null
}

/**
 * One card at its real size (1200 x 675 and so on), drawn from a template. Show it smaller by scaling a wrapper
 * around it, never the card itself: the card's own element is what gets turned into the picture.
 */
export function CardCanvas({ template, data, look, fontsTick, onFit, cardRef }: {
  template: Template
  data: CardData
  look: CardLook
  /** Changes when web fonts finish loading, so headlines are fitted again with the real letter widths. */
  fontsTick: number
  onFit?: (ok: boolean) => void
  cardRef?: Ref<HTMLDivElement>
}) {
  const { w, h } = SIZES[look.size]
  const { head, body, border, accent } = resolveLook(template, look)
  const inner = useRef<HTMLDivElement>(null)
  const inset = border === 'rounded' ? Math.round(Math.min(w, h) * 0.035) : 0
  const iw = w - 2 * inset
  const ih = h - 2 * inset
  const u = Math.min(iw, ih) / 100

  useLayoutEffect(() => {
    const ok = fitHeadlines(inner.current)
    onFit?.(ok)
  })

  return (
    <div ref={cardRef} style={{ position: 'relative', width: w, height: h, overflow: 'hidden', background: border === 'rounded' ? accent : '#fff', fontFamily: body.css, fontWeight: 400 }}>
      <div
        ref={inner}
        data-tick={fontsTick}
        style={{ position: 'absolute', left: inset, top: inset, width: iw, height: ih, overflow: 'hidden', borderRadius: border === 'rounded' ? Math.round(Math.min(w, h) * 0.035) : 0 }}
      >
        {template.render({ w: iw, h: ih, u, wide: iw / ih > 1.3, d: data, accent, head, body })}
        <Frame border={border} accent={accent} frame={template.frame} u={u} />
      </div>
    </div>
  )
}
