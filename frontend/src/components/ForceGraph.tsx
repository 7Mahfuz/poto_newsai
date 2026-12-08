/**
 * A force-directed network on a canvas: nodes repel, links pull, everything drifts to the centre and settles.
 * Drag a node to move it, drag the background to pan, scroll (or pinch) to zoom, click a node to select it.
 * Hovering a node lights up its neighbours. No library: a few hundred nodes are cheap to simulate directly.
 */
import { useEffect, useRef } from 'react'

export interface FGNode {
  id: number
  name: string
  color: string
  size: number // importance; drawn radius grows with its square root
  dim?: boolean
}

export interface FGLink {
  source: number
  target: number
  weight: number
}

type Body = { x: number; y: number; vx: number; vy: number; fixed: boolean }
type View = { x: number; y: number; k: number }

const REPULSE = 2600
const SPRING = 0.035
const LINK_LEN = 70
const GRAVITY = 0.012
const DAMPING = 0.82

function radius(size: number) {
  return Math.min(26, 4 + Math.sqrt(size) * 2.4)
}

function cssVar(name: string, fallback: string) {
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim()
  return v || fallback
}

export function ForceGraph({
  nodes,
  links,
  selected,
  focus,
  onSelect,
  className,
}: {
  nodes: FGNode[]
  links: FGLink[]
  selected: number | null
  /** Changing this moves the camera to that node. */
  focus: { id: number; at: number } | null
  onSelect: (id: number | null) => void
  className?: string
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const bodies = useRef(new Map<number, Body>())
  const view = useRef<View>({ x: 0, y: 0, k: 1 })
  const alpha = useRef(1)
  const hover = useRef<number | null>(null)
  const fitted = useRef(false)
  const data = useRef({ nodes, links, selected })
  const onSelectRef = useRef(onSelect)
  // The animation loop reads the latest props through refs (it is started once).
  useEffect(() => {
    data.current = { nodes, links, selected }
    onSelectRef.current = onSelect
  })

  // New data: keep known positions, place newcomers next to a neighbour (or on a ring), and warm the simulation.
  useEffect(() => {
    const map = bodies.current
    const ids = new Set(nodes.map((n) => n.id))
    for (const id of [...map.keys()]) if (!ids.has(id)) map.delete(id)
    const neighbour = new Map<number, number>()
    for (const l of links) {
      neighbour.set(l.source, l.target)
      neighbour.set(l.target, l.source)
    }
    nodes.forEach((n, i) => {
      if (map.has(n.id)) return
      const near = map.get(neighbour.get(n.id) ?? -1)
      const a = (i / Math.max(1, nodes.length)) * Math.PI * 2 * 7.3
      const r = near ? 20 : 60 + Math.sqrt(i) * 28
      map.set(n.id, { x: (near?.x ?? 0) + Math.cos(a) * r, y: (near?.y ?? 0) + Math.sin(a) * r, vx: 0, vy: 0, fixed: false })
    })
    alpha.current = Math.max(alpha.current, map.size > 0 ? 0.9 : 0)
    if (nodes.length === 0) fitted.current = false
  }, [nodes, links])

  // Move the camera to a node the page asked to focus on.
  useEffect(() => {
    if (!focus) return
    const b = bodies.current.get(focus.id)
    const c = canvasRef.current
    if (!b || !c) return
    const v = view.current
    const k = Math.max(v.k, 1.4)
    const start = { ...v }
    const end = { k, x: c.clientWidth / 2 - b.x * k, y: c.clientHeight / 2 - b.y * k }
    const t0 = performance.now()
    let raf = 0
    const step = (t: number) => {
      const p = Math.min(1, (t - t0) / 600)
      const e = 1 - Math.pow(1 - p, 3)
      view.current = { k: start.k + (end.k - start.k) * e, x: start.x + (end.x - start.x) * e, y: start.y + (end.y - start.y) * e }
      if (p < 1) raf = requestAnimationFrame(step)
    }
    raf = requestAnimationFrame(step)
    return () => cancelAnimationFrame(raf)
  }, [focus])

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    let raf = 0
    let colors = { ink: '#222', line: '#ccc', panel: '#fff', accent: '#c15f3c', faint: '#999' }
    let colorsAt = 0

    const resize = () => {
      const dpr = window.devicePixelRatio || 1
      canvas.width = Math.round(canvas.clientWidth * dpr)
      canvas.height = Math.round(canvas.clientHeight * dpr)
      if (!fitted.current && view.current.x === 0 && view.current.y === 0) {
        view.current = { x: canvas.clientWidth / 2, y: canvas.clientHeight / 2, k: 1 }
      }
    }
    resize()
    const ro = new ResizeObserver(resize)
    ro.observe(canvas)

    const tick = () => {
      const { nodes, links } = data.current
      const map = bodies.current
      const a = alpha.current
      if (a > 0.01) {
        const list = nodes.map((n) => [n, map.get(n.id)!] as const).filter(([, b]) => b)
        for (let i = 0; i < list.length; i++) {
          const [ni, bi] = list[i]
          for (let j = i + 1; j < list.length; j++) {
            const [nj, bj] = list[j]
            let dx = bj.x - bi.x
            let dy = bj.y - bi.y
            let d2 = dx * dx + dy * dy
            if (d2 < 0.01) {
              dx = Math.random() - 0.5
              dy = Math.random() - 0.5
              d2 = 0.25
            }
            if (d2 > 250_000) continue
            const minD = radius(ni.size) + radius(nj.size) + 6
            const f = (REPULSE * a) / d2 + (d2 < minD * minD ? 0.6 * a : 0)
            const d = Math.sqrt(d2)
            const fx = (dx / d) * f
            const fy = (dy / d) * f
            bi.vx -= fx
            bi.vy -= fy
            bj.vx += fx
            bj.vy += fy
          }
        }
        for (const l of links) {
          const s = map.get(l.source)
          const t = map.get(l.target)
          if (!s || !t) continue
          const dx = t.x - s.x
          const dy = t.y - s.y
          const d = Math.sqrt(dx * dx + dy * dy) || 1
          const f = (d - LINK_LEN) * SPRING * a * Math.min(2, 1 + Math.log(l.weight))
          const fx = (dx / d) * f
          const fy = (dy / d) * f
          s.vx += fx
          s.vy += fy
          t.vx -= fx
          t.vy -= fy
        }
        for (const [, b] of list) {
          b.vx -= b.x * GRAVITY * a
          b.vy -= b.y * GRAVITY * a
          if (b.fixed) {
            b.vx = b.vy = 0
            continue
          }
          b.vx *= DAMPING
          b.vy *= DAMPING
          b.x += b.vx
          b.y += b.vy
        }
        alpha.current = a * 0.985
        // Once the layout has mostly settled the first time, zoom so everything fits.
        if (!fitted.current && alpha.current < 0.35 && list.length) {
          fitted.current = true
          let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity
          for (const [, b] of list) {
            minX = Math.min(minX, b.x); maxX = Math.max(maxX, b.x); minY = Math.min(minY, b.y); maxY = Math.max(maxY, b.y)
          }
          const w = canvas.clientWidth, h = canvas.clientHeight
          const k = Math.max(0.25, Math.min(1.6, 0.85 * Math.min(w / Math.max(1, maxX - minX), h / Math.max(1, maxY - minY))))
          view.current = { k, x: w / 2 - ((minX + maxX) / 2) * k, y: h / 2 - ((minY + maxY) / 2) * k }
        }
      }
      draw()
      raf = requestAnimationFrame(tick)
    }

    const draw = () => {
      const now = performance.now()
      if (now - colorsAt > 1000) {
        colors = { ink: cssVar('--c-ink', '#222'), line: cssVar('--c-line', '#ccc'), panel: cssVar('--c-panel', '#fff'), accent: cssVar('--c-accent', '#c15f3c'), faint: cssVar('--c-faint', '#999') }
        colorsAt = now
      }
      const { nodes, links, selected } = data.current
      const map = bodies.current
      const dpr = window.devicePixelRatio || 1
      const v = view.current
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
      ctx.clearRect(0, 0, canvas.clientWidth, canvas.clientHeight)
      ctx.setTransform(dpr * v.k, 0, 0, dpr * v.k, dpr * v.x, dpr * v.y)

      const lit = hover.current ?? selected
      const near = new Set<number>()
      if (lit !== null) {
        near.add(lit)
        for (const l of links) {
          if (l.source === lit) near.add(l.target)
          if (l.target === lit) near.add(l.source)
        }
      }

      for (const l of links) {
        const s = map.get(l.source)
        const t = map.get(l.target)
        if (!s || !t) continue
        const on = lit !== null && (l.source === lit || l.target === lit)
        ctx.strokeStyle = on ? colors.accent : colors.line
        ctx.globalAlpha = lit === null ? 0.8 : on ? 0.95 : 0.25
        ctx.lineWidth = (on ? 1.8 : 1) * Math.min(3, 0.8 + Math.log(1 + l.weight)) / Math.sqrt(v.k)
        ctx.beginPath()
        ctx.moveTo(s.x, s.y)
        ctx.lineTo(t.x, t.y)
        ctx.stroke()
      }
      ctx.globalAlpha = 1

      const fontPx = 11.5 / Math.max(0.6, Math.min(v.k, 2.2))
      ctx.font = `500 ${fontPx}px 'Inter', system-ui, sans-serif`
      ctx.textAlign = 'center'
      ctx.textBaseline = 'top'
      // Draw dim nodes first, lit ones on top.
      const order = [...nodes].sort((a, b) => Number(near.has(a.id)) - Number(near.has(b.id)) || a.size - b.size)
      for (const n of order) {
        const b = map.get(n.id)
        if (!b) continue
        const r = radius(n.size)
        const faded = (lit !== null && !near.has(n.id)) || n.dim
        ctx.globalAlpha = faded ? 0.22 : 1
        ctx.beginPath()
        ctx.arc(b.x, b.y, r, 0, Math.PI * 2)
        ctx.fillStyle = n.color
        ctx.fill()
        ctx.lineWidth = (n.id === selected ? 3 : 1.5) / Math.sqrt(v.k)
        ctx.strokeStyle = n.id === selected ? colors.ink : colors.panel
        ctx.stroke()
        const showLabel = near.has(n.id) || r * v.k > 11 || v.k > 1.7
        if (showLabel) {
          const label = n.name.length > 34 ? `${n.name.slice(0, 32)}…` : n.name
          ctx.globalAlpha = faded ? 0.3 : 1
          ctx.lineWidth = 3 / v.k
          ctx.strokeStyle = colors.panel
          ctx.strokeText(label, b.x, b.y + r + 3)
          ctx.fillStyle = colors.ink
          ctx.fillText(label, b.x, b.y + r + 3)
        }
      }
      ctx.globalAlpha = 1
    }

    raf = requestAnimationFrame(tick)

    // ---- pointer: drag nodes, pan, zoom, hover, click ----
    const toWorld = (cx: number, cy: number) => {
      const v = view.current
      return { x: (cx - v.x) / v.k, y: (cy - v.y) / v.k }
    }
    const hit = (cx: number, cy: number): number | null => {
      const p = toWorld(cx, cy)
      let best: number | null = null
      let bestD = Infinity
      for (const n of data.current.nodes) {
        const b = bodies.current.get(n.id)
        if (!b) continue
        const r = radius(n.size) + 4 / view.current.k
        const d = (b.x - p.x) ** 2 + (b.y - p.y) ** 2
        if (d < r * r && d < bestD) {
          best = n.id
          bestD = d
        }
      }
      return best
    }
    let drag: { id: number | null; sx: number; sy: number; vx: number; vy: number; moved: boolean } | null = null
    const local = (e: PointerEvent | WheelEvent) => {
      const rect = canvas.getBoundingClientRect()
      return { x: e.clientX - rect.left, y: e.clientY - rect.top }
    }
    const onDown = (e: PointerEvent) => {
      const p = local(e)
      const id = hit(p.x, p.y)
      drag = { id, sx: p.x, sy: p.y, vx: view.current.x, vy: view.current.y, moved: false }
      canvas.setPointerCapture(e.pointerId)
      if (id !== null) {
        const b = bodies.current.get(id)
        if (b) b.fixed = true
      }
    }
    const onMove = (e: PointerEvent) => {
      const p = local(e)
      if (!drag) {
        const id = hit(p.x, p.y)
        if (id !== hover.current) {
          hover.current = id
          canvas.style.cursor = id !== null ? 'pointer' : 'grab'
        }
        return
      }
      if (Math.abs(p.x - drag.sx) + Math.abs(p.y - drag.sy) > 3) drag.moved = true
      if (drag.id !== null) {
        const b = bodies.current.get(drag.id)
        if (b) {
          const w = toWorld(p.x, p.y)
          b.x = w.x
          b.y = w.y
          alpha.current = Math.max(alpha.current, 0.3)
        }
      } else {
        view.current = { ...view.current, x: drag.vx + p.x - drag.sx, y: drag.vy + p.y - drag.sy }
        canvas.style.cursor = 'grabbing'
      }
    }
    const onUp = () => {
      if (!drag) return
      if (drag.id !== null) {
        const b = bodies.current.get(drag.id)
        if (b) b.fixed = false
      }
      if (!drag.moved) onSelectRef.current(drag.id)
      drag = null
      canvas.style.cursor = hover.current !== null ? 'pointer' : 'grab'
    }
    const onWheel = (e: WheelEvent) => {
      e.preventDefault()
      const p = local(e)
      const v = view.current
      const k = Math.max(0.15, Math.min(4, v.k * Math.exp(-e.deltaY * 0.0015)))
      view.current = { k, x: p.x - ((p.x - v.x) / v.k) * k, y: p.y - ((p.y - v.y) / v.k) * k }
    }
    const onLeave = () => {
      hover.current = null
    }
    canvas.addEventListener('pointerdown', onDown)
    canvas.addEventListener('pointermove', onMove)
    canvas.addEventListener('pointerup', onUp)
    canvas.addEventListener('pointercancel', onUp)
    canvas.addEventListener('pointerleave', onLeave)
    canvas.addEventListener('wheel', onWheel, { passive: false })
    canvas.style.cursor = 'grab'
    return () => {
      cancelAnimationFrame(raf)
      ro.disconnect()
      canvas.removeEventListener('pointerdown', onDown)
      canvas.removeEventListener('pointermove', onMove)
      canvas.removeEventListener('pointerup', onUp)
      canvas.removeEventListener('pointercancel', onUp)
      canvas.removeEventListener('pointerleave', onLeave)
      canvas.removeEventListener('wheel', onWheel)
    }
  }, [])

  return <canvas ref={canvasRef} className={className} style={{ touchAction: 'none' }} aria-label="Network map of the ecosystem. Use the list and search to browse it without a mouse." />
}
