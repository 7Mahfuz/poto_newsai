/**
 * News card templates for the card studio: each one is a layout drawn with plain HTML and inline CSS (no classes),
 * so the finished card can be turned into a picture in the browser (see render.ts). Sizes are in `u` units: one
 * hundredth of the card's short side, so every layout works wide, square and tall.
 */
import type { CSSProperties, ReactNode } from 'react'

export type CardSize = 'wide' | 'square' | 'tall'
export const SIZES: Record<CardSize, { w: number; h: number; label: string; hint: string }> = {
  wide: { w: 1200, h: 675, label: 'Wide', hint: '16:9 · the article image, X, LinkedIn' },
  square: { w: 1080, h: 1080, label: 'Square', hint: '1:1 · Instagram and Facebook posts' },
  tall: { w: 1080, h: 1350, label: 'Tall', hint: '4:5 · Instagram portrait' },
}

export interface FontDef {
  id: string
  name: string
  /** The Google Fonts family name. */
  family: string
  /** The weight headlines use (one the font has). */
  head: number
  css: string
}

const sans = 'ui-sans-serif, system-ui, sans-serif'
const serif = 'ui-serif, Georgia, serif'
export const FONTS: FontDef[] = [
  { id: 'inter', name: 'Inter', family: 'Inter', head: 800, css: `'Inter', ${sans}` },
  { id: 'montserrat', name: 'Montserrat', family: 'Montserrat', head: 800, css: `'Montserrat', ${sans}` },
  { id: 'space', name: 'Space Grotesk', family: 'Space Grotesk', head: 700, css: `'Space Grotesk', ${sans}` },
  { id: 'oswald', name: 'Oswald', family: 'Oswald', head: 700, css: `'Oswald', ${sans}` },
  { id: 'bebas', name: 'Bebas Neue', family: 'Bebas Neue', head: 400, css: `'Bebas Neue', ${sans}` },
  { id: 'archivo', name: 'Archivo Black', family: 'Archivo Black', head: 400, css: `'Archivo Black', ${sans}` },
  { id: 'playfair', name: 'Playfair Display', family: 'Playfair Display', head: 900, css: `'Playfair Display', ${serif}` },
  { id: 'dmserif', name: 'DM Serif Display', family: 'DM Serif Display', head: 400, css: `'DM Serif Display', ${serif}` },
  { id: 'merriweather', name: 'Merriweather', family: 'Merriweather', head: 900, css: `'Merriweather', ${serif}` },
  { id: 'baskerville', name: 'Libre Baskerville', family: 'Libre Baskerville', head: 700, css: `'Libre Baskerville', ${serif}` },
  { id: 'lora', name: 'Lora', family: 'Lora', head: 700, css: `'Lora', ${serif}` },
  { id: 'slab', name: 'Roboto Slab', family: 'Roboto Slab', head: 800, css: `'Roboto Slab', ${serif}` },
]
export const fontById = (id: string) => FONTS.find((f) => f.id === id) ?? FONTS[0]
/** Small text (labels, names, dates) is set in one of these, at 400 and 700. */
export const BODY_WEIGHTS = [400, 700]

/** Every font the studio shows, for one stylesheet link (the live previews). */
export const PREVIEW_FONTS_URL =
  'https://fonts.googleapis.com/css2?' +
  FONTS.map((f) => {
    // Bebas Neue, Archivo Black and DM Serif Display come in one weight only: no weight list for them.
    const weights = [...new Set([f.head, ...BODY_WEIGHTS])].sort((a, b) => a - b)
    const axis = f.head === 400 ? '' : `:wght@${weights.join(';')}`
    return `family=${f.family.replace(/ /g, '+')}${axis}`
  }).join('&') +
  '&display=swap'

export type BorderId = 'none' | 'thin' | 'double' | 'thick' | 'rounded' | 'corners'
export const BORDERS: { id: BorderId; name: string; hint: string }[] = [
  { id: 'none', name: 'None', hint: 'No border' },
  { id: 'thin', name: 'Thin frame', hint: 'A fine line inside the edge' },
  { id: 'double', name: 'Double line', hint: 'Two lines, like a printed page' },
  { id: 'thick', name: 'Thick edge', hint: 'A solid border in the accent colour' },
  { id: 'rounded', name: 'Rounded', hint: 'The card sits on the accent colour with rounded corners' },
  { id: 'corners', name: 'Corner marks', hint: 'Four corner brackets in the accent colour' },
]

export const ACCENTS: { name: string; color: string }[] = [
  { name: 'Potomac blue', color: '#3366cc' },
  { name: 'Red', color: '#d7262e' },
  { name: 'Navy', color: '#0b1f3a' },
  { name: 'Teal', color: '#0f766e' },
  { name: 'Green', color: '#15803d' },
  { name: 'Gold', color: '#b7862b' },
  { name: 'Purple', color: '#6d28d9' },
  { name: 'Charcoal', color: '#191c20' },
]

/** What goes on the card. Pictures are data: addresses, so the finished card carries them inside. */
export interface CardData {
  headline: string
  label: string
  org: string
  date: string
  photo: string | null
  logo: string | null
}

export interface RenderProps {
  w: number
  h: number
  /** One hundredth of the short side. */
  u: number
  wide: boolean
  d: CardData
  accent: string
  head: FontDef
  body: FontDef
}

export interface Template {
  id: string
  name: string
  hint: string
  /** Looks best with a picture (still works without one). */
  photo: boolean
  font: string
  bodyFont: string
  accent: string
  border: BorderId
  /** The colour of thin, double and corner borders on this layout. */
  frame: string
  render: (p: RenderProps) => ReactNode
}

// ---- Pieces the layouts share -------------------------------------------------------------------------------

const fill: CSSProperties = { position: 'absolute', inset: 0, width: '100%', height: '100%' }
const cover: CSSProperties = { ...fill, objectFit: 'cover', display: 'block' }

/**
 * The headline: fills the space it is given, and its size is fitted to that space after drawing (fitHeadlines),
 * from `max` down to `min` u.
 */
function Headline({ text, p, max, min, align = 'center', style }: { text: string; p: RenderProps; max: number; min: number; align?: 'start' | 'center' | 'end'; style?: CSSProperties }) {
  return (
    <div
      data-fit-box=""
      data-max={Math.round(max * p.u)}
      data-min={Math.round(min * p.u)}
      style={{ flex: '1 1 0', minHeight: 0, overflow: 'hidden', display: 'flex', flexDirection: 'column', justifyContent: align === 'end' ? 'flex-end' : align === 'start' ? 'flex-start' : 'center' }}
    >
      <div data-fit-text="" style={{ margin: 0, fontFamily: p.head.css, fontWeight: p.head.head, lineHeight: 1.1, fontSize: Math.round(max * p.u), overflowWrap: 'break-word', ...style }}>
        {text}
      </div>
    </div>
  )
}

function Pill({ p, children, bg, color = '#fff', style }: { p: RenderProps; children: ReactNode; bg: string; color?: string; style?: CSSProperties }) {
  return (
    <span style={{ display: 'inline-block', alignSelf: 'flex-start', background: bg, color, fontFamily: p.body.css, fontWeight: 700, fontSize: Math.round(2.6 * p.u), letterSpacing: '0.08em', textTransform: 'uppercase', padding: `${Math.round(0.9 * p.u)}px ${Math.round(2 * p.u)}px`, borderRadius: 999, lineHeight: 1.2, ...style }}>
      {children}
    </span>
  )
}

function LogoTile({ p, src, size = 9 }: { p: RenderProps; src: string; size?: number }) {
  const s = Math.round(size * p.u)
  return (
    <span style={{ display: 'inline-flex', flex: 'none', alignItems: 'center', justifyContent: 'center', width: s, height: s, background: '#fff', borderRadius: Math.round(1.6 * p.u), padding: Math.round(0.9 * p.u), boxSizing: 'border-box' }}>
      <img src={src} alt="" style={{ maxWidth: '100%', maxHeight: '100%', objectFit: 'contain', display: 'block' }} />
    </span>
  )
}

/** The organization's logo and name, and the date, on one line. */
function Meta({ p, color, dot, logo = true, style }: { p: RenderProps; color: string; dot?: string; logo?: boolean; style?: CSSProperties }) {
  const { org, date } = p.d
  if (!org && !date && !(logo && p.d.logo)) return null
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: Math.round(2 * p.u), fontFamily: p.body.css, fontSize: Math.round(2.9 * p.u), color, lineHeight: 1.25, ...style }}>
      {logo && p.d.logo && <LogoTile p={p} src={p.d.logo} />}
      {org && <span style={{ fontWeight: 700, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', minWidth: 0 }}>{org}</span>}
      {org && date && <span style={{ color: dot ?? color, opacity: dot ? 1 : 0.6 }}>•</span>}
      {date && <span style={{ whiteSpace: 'nowrap', opacity: 0.85 }}>{date}</span>}
    </div>
  )
}

const px = (p: RenderProps, n: number) => Math.round(n * p.u)

// ---- The layouts --------------------------------------------------------------------------------------------

const classic: Template = {
  id: 'classic',
  name: 'Charcoal classic',
  hint: 'The house card: charcoal, blue and red',
  photo: false,
  font: 'inter',
  bodyFont: 'inter',
  accent: '#3366cc',
  border: 'none',
  frame: 'rgba(255,255,255,.45)',
  render: (p) => (
    <div style={{ ...fill, background: 'linear-gradient(135deg, #2a3038 0%, #191c20 55%)' }}>
      {p.d.photo && (
        <>
          <img src={p.d.photo} alt="" style={{ ...cover, opacity: 0.28 }} />
          <div style={{ ...fill, background: 'linear-gradient(90deg, rgba(25,28,32,.95) 30%, rgba(25,28,32,.55))' }} />
        </>
      )}
      <div style={{ ...fill, boxSizing: 'border-box', padding: px(p, 9), display: 'flex', flexDirection: 'column', gap: px(p, 4) }}>
        {p.d.label && <Pill p={p} bg={p.accent}>{p.d.label}</Pill>}
        <div style={{ flex: '1 1 0', minHeight: 0, display: 'flex', borderLeft: `${px(p, 0.9)}px solid #e8202a`, paddingLeft: px(p, 3.5) }}>
          <Headline text={p.d.headline} p={p} max={11} min={4.6} style={{ color: '#fff', lineHeight: 1.12 }} />
        </div>
        <Meta p={p} color="#c9ced6" dot="#e8202a" />
      </div>
      <div style={{ position: 'absolute', left: 0, bottom: 0, height: px(p, 1.8), width: '70%', background: p.accent }} />
      <div style={{ position: 'absolute', right: 0, bottom: 0, height: px(p, 1.8), width: '30%', background: '#e8202a' }} />
    </div>
  ),
}

const overlay: Template = {
  id: 'overlay',
  name: 'Photo overlay',
  hint: 'Full photo, headline on a dark fade',
  photo: true,
  font: 'oswald',
  bodyFont: 'inter',
  accent: '#d7262e',
  border: 'thin',
  frame: 'rgba(255,255,255,.75)',
  render: (p) => (
    <div style={{ ...fill, background: `linear-gradient(160deg, ${p.accent} 0%, #0b1f3a 75%)` }}>
      {p.d.photo && <img src={p.d.photo} alt="" style={cover} />}
      <div style={{ ...fill, background: 'linear-gradient(to top, rgba(0,0,0,.88) 0%, rgba(0,0,0,.6) 42%, rgba(0,0,0,0) 78%)' }} />
      <div style={{ ...fill, boxSizing: 'border-box', padding: px(p, 8), display: 'flex', flexDirection: 'column', gap: px(p, 2.4) }}>
        {p.d.label && <Pill p={p} bg={p.accent} style={{ borderRadius: px(p, 0.6) }}>{p.d.label}</Pill>}
        <Headline text={p.d.headline} p={p} max={10.5} min={4.4} align="end" style={{ color: '#fff', lineHeight: 1.06, textShadow: '0 2px 12px rgba(0,0,0,.35)' }} />
        <div style={{ width: px(p, 12), height: px(p, 0.7), background: p.accent }} />
        <Meta p={p} color="rgba(255,255,255,.88)" />
      </div>
    </div>
  ),
}

const split: Template = {
  id: 'split',
  name: 'Split',
  hint: 'Photo on one side, an elegant serif on cream',
  photo: true,
  font: 'playfair',
  bodyFont: 'inter',
  accent: '#3366cc',
  border: 'none',
  frame: '#16181d',
  render: (p) => (
    <div style={{ ...fill, display: 'flex', flexDirection: p.wide ? 'row' : 'column', background: '#f6f2ea' }}>
      <div style={{ position: 'relative', flex: p.wide ? '0 0 46%' : '0 0 48%', overflow: 'hidden', background: `linear-gradient(135deg, ${p.accent}, #0b1f3a)` }}>
        {p.d.photo ? (
          <img src={p.d.photo} alt="" style={cover} />
        ) : (
          <div style={{ ...fill, display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'rgba(255,255,255,.18)', fontFamily: p.head.css, fontWeight: p.head.head, fontSize: px(p, 16), textTransform: 'uppercase', textAlign: 'center' }}>
            {p.d.label || 'News'}
          </div>
        )}
      </div>
      <div style={{ flex: '1 1 0', minWidth: 0, minHeight: 0, boxSizing: 'border-box', padding: px(p, 7), display: 'flex', flexDirection: 'column', gap: px(p, 3) }}>
        {p.d.label && (
          <div style={{ display: 'flex', alignItems: 'center', gap: px(p, 1.6), fontFamily: p.body.css, fontWeight: 700, fontSize: px(p, 2.5), letterSpacing: '0.14em', textTransform: 'uppercase', color: p.accent }}>
            <span style={{ width: px(p, 5), height: px(p, 0.5), background: p.accent }} />
            {p.d.label}
          </div>
        )}
        <Headline text={p.d.headline} p={p} max={8.6} min={3.8} style={{ color: '#16181d', lineHeight: 1.12 }} />
        <Meta p={p} color="#4a4f57" dot={p.accent} />
      </div>
    </div>
  ),
}

const broadsheet: Template = {
  id: 'broadsheet',
  name: 'Broadsheet',
  hint: 'Newspaper page: rules, serif type, paper',
  photo: false,
  font: 'merriweather',
  bodyFont: 'merriweather',
  accent: '#d7262e',
  border: 'double',
  frame: '#1a1a1a',
  render: (p) => {
    const row = p.wide && p.d.photo
    return (
      <div style={{ ...fill, background: 'radial-gradient(circle at 20% 15%, #fbf7ee 0%, #f1ebdd 60%, #e9e1cf 100%)', color: '#151515' }}>
        <div style={{ ...fill, boxSizing: 'border-box', padding: px(p, 7.5), display: 'flex', flexDirection: 'column', gap: px(p, 2.6) }}>
          <div style={{ borderTop: `${px(p, 0.7)}px solid #151515`, borderBottom: `${Math.max(2, px(p, 0.2))}px solid #151515`, padding: `${px(p, 1.2)}px 0`, display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontFamily: p.body.css, fontWeight: 700, fontSize: px(p, 2.5), letterSpacing: '0.16em', textTransform: 'uppercase' }}>
            <span style={{ color: p.accent }}>{p.d.label || 'News'}</span>
            <span style={{ fontWeight: 400, letterSpacing: '0.06em' }}>{p.d.date}</span>
          </div>
          <div style={{ flex: '1 1 0', minHeight: 0, display: 'flex', flexDirection: row ? 'row' : 'column', gap: px(p, 4) }}>
            <Headline text={p.d.headline} p={p} max={row ? 8 : 9.5} min={3.6} style={{ lineHeight: 1.14, textAlign: row ? 'left' : 'center' }} />
            {p.d.photo && (
              <div style={{ position: 'relative', flex: row ? '0 0 40%' : '0 0 44%', border: `${Math.max(2, px(p, 0.25))}px solid #151515`, overflow: 'hidden', filter: 'grayscale(.15) sepia(.12)' }}>
                <img src={p.d.photo} alt="" style={cover} />
              </div>
            )}
          </div>
          {(p.d.org || p.d.logo) && (
            <div style={{ borderTop: `${Math.max(2, px(p, 0.2))}px solid #151515`, paddingTop: px(p, 1.4), display: 'flex', justifyContent: 'center' }}>
              <Meta p={{ ...p, d: { ...p.d, date: '' } }} color="#151515" style={{ fontStyle: 'italic' }} />
            </div>
          )}
        </div>
      </div>
    )
  },
}

const bulletin: Template = {
  id: 'bulletin',
  name: 'Bulletin',
  hint: 'A coloured band and tall capitals on navy',
  photo: false,
  font: 'bebas',
  bodyFont: 'inter',
  accent: '#d7262e',
  border: 'none',
  frame: 'rgba(255,255,255,.5)',
  render: (p) => (
    <div style={{ ...fill, background: '#0b1f3a' }}>
      {p.d.photo && (
        <>
          <img src={p.d.photo} alt="" style={p.wide ? { ...cover, left: 'auto', width: '58%' } : { ...cover, bottom: 'auto', height: '55%' }} />
          <div style={{ ...fill, background: p.wide ? 'linear-gradient(90deg, #0b1f3a 42%, rgba(11,31,58,.75) 60%, rgba(11,31,58,.1))' : 'linear-gradient(0deg, #0b1f3a 45%, rgba(11,31,58,.7) 62%, rgba(11,31,58,.1))' }} />
        </>
      )}
      <div style={{ ...fill, display: 'flex', flexDirection: 'column' }}>
        <div style={{ flex: 'none', background: p.accent, color: '#fff', display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: `${px(p, 1.6)}px ${px(p, 7)}px` }}>
          <span style={{ fontFamily: p.head.css, fontWeight: p.head.head, fontSize: px(p, 5), letterSpacing: '0.06em', textTransform: 'uppercase', lineHeight: 1 }}>{p.d.label || 'News'}</span>
          <span style={{ fontFamily: p.body.css, fontWeight: 700, fontSize: px(p, 2.6), letterSpacing: '0.08em', textTransform: 'uppercase' }}>{p.d.date}</span>
        </div>
        <div style={{ flex: '1 1 0', minHeight: 0, boxSizing: 'border-box', padding: `${px(p, 5)}px ${px(p, 7)}px ${px(p, 6)}px`, display: 'flex', flexDirection: 'column', gap: px(p, 3), width: p.wide && p.d.photo ? '64%' : '100%' }}>
          <Headline text={p.d.headline} p={p} max={14} min={5.5} align={p.wide ? 'center' : 'end'} style={{ color: '#fff', lineHeight: 0.98, textTransform: 'uppercase' }} />
          <Meta p={{ ...p, d: { ...p.d, date: '' } }} color="rgba(255,255,255,.8)" />
        </div>
      </div>
    </div>
  ),
}

const bold: Template = {
  id: 'bold',
  name: 'Bold block',
  hint: 'Solid colour and heavy type',
  photo: false,
  font: 'archivo',
  bodyFont: 'inter',
  accent: '#3366cc',
  border: 'thin',
  frame: 'rgba(255,255,255,.6)',
  render: (p) => {
    const row = p.wide
    return (
      <div style={{ ...fill, background: p.accent, color: '#fff', boxSizing: 'border-box', padding: px(p, 8), display: 'flex', flexDirection: row ? 'row' : 'column-reverse', gap: px(p, 5) }}>
        <div style={{ flex: '1 1 0', minWidth: 0, minHeight: 0, display: 'flex', flexDirection: 'column', gap: px(p, 3) }}>
          {p.d.label && <Pill p={p} bg="transparent" style={{ border: `${Math.max(2, px(p, 0.4))}px solid #fff`, borderRadius: px(p, 0.6) }}>{p.d.label}</Pill>}
          <Headline text={p.d.headline} p={p} max={10} min={4.2} style={{ lineHeight: 1.04 }} />
          <Meta p={p} color="rgba(255,255,255,.9)" />
        </div>
        {p.d.photo && (
          <div style={{ position: 'relative', flex: row ? '0 0 38%' : '0 0 42%', borderRadius: px(p, 3), overflow: 'hidden', border: `${px(p, 0.9)}px solid #fff`, boxShadow: '0 12px 40px rgba(0,0,0,.25)' }}>
            <img src={p.d.photo} alt="" style={cover} />
          </div>
        )}
      </div>
    )
  },
}

const minimal: Template = {
  id: 'minimal',
  name: 'Minimal',
  hint: 'White, calm, lots of space',
  photo: false,
  font: 'space',
  bodyFont: 'inter',
  accent: '#3366cc',
  border: 'thin',
  frame: '#d6d6d6',
  render: (p) => {
    const row = p.wide
    return (
      <div style={{ ...fill, background: '#fff', color: '#111', boxSizing: 'border-box', padding: px(p, 8), display: 'flex', flexDirection: row ? 'row' : 'column-reverse', gap: px(p, 5) }}>
        <div style={{ flex: '1 1 0', minWidth: 0, minHeight: 0, display: 'flex', flexDirection: 'column', gap: px(p, 3) }}>
          {p.d.label && (
            <div style={{ display: 'flex', alignItems: 'center', gap: px(p, 1.4), fontFamily: p.body.css, fontWeight: 700, fontSize: px(p, 2.5), letterSpacing: '0.12em', textTransform: 'uppercase', color: '#555' }}>
              <span style={{ width: px(p, 1.8), height: px(p, 1.8), borderRadius: 999, background: p.accent }} />
              {p.d.label}
            </div>
          )}
          <Headline text={p.d.headline} p={p} max={9} min={3.8} style={{ lineHeight: 1.1, letterSpacing: '-0.01em' }} />
          <div style={{ borderTop: '2px solid #e5e5e5', paddingTop: px(p, 2) }}>
            <Meta p={p} color="#5b5b5b" dot={p.accent} />
          </div>
        </div>
        {p.d.photo && (
          <div style={{ position: 'relative', flex: row ? '0 0 40%' : '0 0 44%', borderRadius: px(p, 2.4), overflow: 'hidden' }}>
            <img src={p.d.photo} alt="" style={cover} />
          </div>
        )}
      </div>
    )
  },
}

const magazine: Template = {
  id: 'magazine',
  name: 'Magazine',
  hint: 'Photo with a white story panel',
  photo: true,
  font: 'dmserif',
  bodyFont: 'inter',
  accent: '#d7262e',
  border: 'none',
  frame: 'rgba(255,255,255,.8)',
  render: (p) => (
    <div style={{ ...fill, background: `repeating-linear-gradient(135deg, ${p.accent} 0 ${px(p, 3)}px, #0b1f3a ${px(p, 3)}px ${px(p, 6)}px)` }}>
      {p.d.photo && <img src={p.d.photo} alt="" style={cover} />}
      <div
        style={{
          position: 'absolute',
          left: px(p, 6),
          bottom: px(p, 6),
          width: p.wide ? '56%' : `calc(100% - ${px(p, 12)}px)`,
          height: p.wide ? '64%' : '44%',
          boxSizing: 'border-box',
          background: 'rgba(255,255,255,.97)',
          padding: px(p, 4.4),
          display: 'flex',
          flexDirection: 'column',
          gap: px(p, 2),
          boxShadow: '0 18px 50px rgba(0,0,0,.3)',
          borderTop: `${px(p, 1.1)}px solid ${p.accent}`,
        }}
      >
        {p.d.label && <div style={{ fontFamily: p.body.css, fontWeight: 700, fontSize: px(p, 2.4), letterSpacing: '0.14em', textTransform: 'uppercase', color: p.accent }}>{p.d.label}</div>}
        <Headline text={p.d.headline} p={p} max={8} min={3.4} style={{ color: '#121212', lineHeight: 1.08 }} />
        <Meta p={p} color="#4a4a4a" dot={p.accent} />
      </div>
    </div>
  ),
}

const snapshot: Template = {
  id: 'snapshot',
  name: 'Snapshot',
  hint: 'A tilted instant photo on warm paper',
  photo: true,
  font: 'lora',
  bodyFont: 'inter',
  accent: '#b7862b',
  border: 'none',
  frame: '#3a3a3a',
  render: (p) => {
    const row = p.wide
    const s = px(p, 1.8)
    return (
      <div style={{ ...fill, background: `repeating-linear-gradient(45deg, rgba(0,0,0,.025) 0 2px, transparent 2px ${px(p, 2)}px), #ece6da`, boxSizing: 'border-box', padding: px(p, 8), display: 'flex', flexDirection: row ? 'row' : 'column', alignItems: 'stretch', gap: px(p, 6) }}>
        <div style={{ flex: row ? '0 0 42%' : '0 0 56%', display: 'flex', alignItems: 'center', justifyContent: 'center', minHeight: 0 }}>
          <div style={{ background: '#fff', padding: `${s}px ${s}px ${px(p, 7)}px`, boxShadow: '0 14px 34px rgba(0,0,0,.22)', transform: 'rotate(-3deg)', width: row ? '100%' : 'auto', height: row ? 'auto' : '100%', aspectRatio: '1 / 1.08', boxSizing: 'border-box', display: 'flex' }}>
            <div style={{ position: 'relative', flex: 1, overflow: 'hidden', background: p.accent }}>
              {p.d.photo ? (
                <img src={p.d.photo} alt="" style={cover} />
              ) : (
                <div style={{ ...fill, display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#fff', fontFamily: p.head.css, fontWeight: p.head.head, fontSize: px(p, 6), textAlign: 'center', padding: px(p, 2), boxSizing: 'border-box' }}>{p.d.label || 'News'}</div>
              )}
            </div>
          </div>
        </div>
        <div style={{ flex: '1 1 0', minWidth: 0, minHeight: 0, display: 'flex', flexDirection: 'column', gap: px(p, 2.6) }}>
          {p.d.label && <Pill p={p} bg={p.accent}>{p.d.label}</Pill>}
          <Headline text={p.d.headline} p={p} max={8.4} min={3.6} style={{ color: '#1d1d1f', lineHeight: 1.14 }} />
          <Meta p={p} color="#47423a" dot={p.accent} />
        </div>
      </div>
    )
  },
}

const quote: Template = {
  id: 'quote',
  name: 'Quote',
  hint: 'For a statement: big quote marks, name below',
  photo: false,
  font: 'playfair',
  bodyFont: 'inter',
  accent: '#d7262e',
  border: 'corners',
  frame: 'rgba(255,255,255,.5)',
  render: (p) => (
    <div style={{ ...fill, background: 'radial-gradient(circle at 80% 10%, #262b33 0%, #14171c 60%)', color: '#fff' }}>
      <div style={{ position: 'absolute', left: px(p, 10), top: px(p, 6), fontFamily: p.head.css, fontWeight: p.head.head, fontSize: px(p, 30), color: p.accent, lineHeight: 0.8 }}>“</div>
      <div style={{ ...fill, boxSizing: 'border-box', padding: `${px(p, 20)}px ${px(p, 10)}px ${px(p, 9)}px`, display: 'flex', flexDirection: 'column', gap: px(p, 4) }}>
        <Headline text={p.d.headline} p={p} max={9.5} min={3.6} style={{ lineHeight: 1.18 }} />
        <div style={{ display: 'flex', alignItems: 'center', gap: px(p, 2.4) }}>
          {p.d.photo && <img src={p.d.photo} alt="" style={{ width: px(p, 13), height: px(p, 13), borderRadius: 999, objectFit: 'cover', border: `${px(p, 0.6)}px solid ${p.accent}`, flex: 'none' }} />}
          {!p.d.photo && p.d.logo && <LogoTile p={p} src={p.d.logo} size={11} />}
          <div style={{ fontFamily: p.body.css, minWidth: 0 }}>
            <div style={{ fontWeight: 700, fontSize: px(p, 3.2), letterSpacing: '0.1em', textTransform: 'uppercase', color: p.accent }}>{p.d.org ? `— ${p.d.org}` : p.d.label}</div>
            {p.d.date && <div style={{ fontSize: px(p, 2.6), color: 'rgba(255,255,255,.65)', marginTop: px(p, 0.6) }}>{p.d.date}</div>}
          </div>
        </div>
      </div>
    </div>
  ),
}

export const TEMPLATES: Template[] = [classic, overlay, split, magazine, broadsheet, bulletin, bold, minimal, snapshot, quote]
export const templateById = (id: string) => TEMPLATES.find((t) => t.id === id) ?? TEMPLATES[0]
