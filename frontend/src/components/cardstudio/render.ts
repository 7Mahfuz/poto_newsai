/**
 * Turning a card (plain HTML with inline styles) into a JPEG in the browser, with no server and no AI: the card
 * is copied into an SVG <foreignObject>, drawn on a canvas and saved. A picture drawn this way may not load
 * anything from outside, so its photos are data: addresses already and its fonts are put inside it here.
 */
import { BODY_WEIGHTS, PREVIEW_FONTS_URL } from './templates'
import type { FontDef } from './templates'

let previewFonts: Promise<void> | null = null

/** Load every studio font once, for the live previews. */
export function loadPreviewFonts(): Promise<void> {
  if (!previewFonts) {
    previewFonts = new Promise((resolve) => {
      const link = document.createElement('link')
      link.rel = 'stylesheet'
      link.href = PREVIEW_FONTS_URL
      link.onload = () => resolve()
      link.onerror = () => resolve() // the previews fall back to system fonts
      document.head.appendChild(link)
    })
  }
  return previewFonts
}

const blobToDataUrl = (blob: Blob) =>
  new Promise<string>((resolve, reject) => {
    const r = new FileReader()
    r.onload = () => resolve(r.result as string)
    r.onerror = () => reject(r.error)
    r.readAsDataURL(blob)
  })

/**
 * A picture as a data: address, at most `max` px on its longer side (a 4000 px phone photo would make the card
 * slow to draw and the saved picture no sharper).
 */
export async function pictureDataUrl(blob: Blob, max = 1600): Promise<string> {
  const bitmap = await createImageBitmap(blob)
  const scale = Math.min(1, max / Math.max(bitmap.width, bitmap.height))
  const canvas = document.createElement('canvas')
  canvas.width = Math.round(bitmap.width * scale)
  canvas.height = Math.round(bitmap.height * scale)
  canvas.getContext('2d')!.drawImage(bitmap, 0, 0, canvas.width, canvas.height)
  bitmap.close()
  // PNG keeps a logo's see-through background; photos are smaller as JPEG.
  return canvas.toDataURL(blob.type === 'image/png' ? 'image/png' : 'image/jpeg', 0.9)
}

/**
 * @font-face rules with the font files inside, for the fonts a card uses: only the letters on the card (Google
 * Fonts makes a file of just those), so this is a few kilobytes a font. Throws when a font can't be fetched.
 */
export async function embeddedFontCss(fonts: { font: FontDef; weights: number[] }[], text: string): Promise<string> {
  const letters = [...new Set(`${text}${text.toUpperCase()}${text.toLowerCase()}“”‘’—–•…0123456789 `)].join('')
  const rules = await Promise.all(
    fonts.flatMap(({ font, weights }) =>
      [...new Set(weights)].map(async (weight) => {
        const axis = font.head === 400 ? '' : `:wght@${weight}`
        const url = `https://fonts.googleapis.com/css2?family=${font.family.replace(/ /g, '+')}${axis}&text=${encodeURIComponent(letters)}`
        const css = await (await fetch(url)).text()
        const files = [...css.matchAll(/url\((https:[^)]+)\)/g)].map((m) => m[1])
        if (!files.length) throw new Error(`No font file for ${font.name}`)
        let out = css
        for (const file of files) {
          const res = await fetch(file)
          if (!res.ok) throw new Error(`${font.name} didn't download`)
          out = out.replace(file, await blobToDataUrl(await res.blob()))
        }
        return out
      }),
    ),
  )
  return rules.join('\n')
}

/** The fonts (and weights) a card with this headline font and small-text font needs. */
export function fontsFor(head: FontDef, body: FontDef): { font: FontDef; weights: number[] }[] {
  if (head.id === body.id) return [{ font: head, weights: [head.head, ...BODY_WEIGHTS] }]
  return [
    { font: head, weights: [head.head] },
    { font: body, weights: BODY_WEIGHTS },
  ]
}

const loadImage = (src: string) =>
  new Promise<HTMLImageElement>((resolve, reject) => {
    const img = new Image()
    img.onload = () => resolve(img)
    img.onerror = () => reject(new Error('The card could not be drawn as a picture.'))
    img.src = src
  })

/**
 * The app's own base styles (Tailwind's reset) that the live preview is laid out with. A picture drawn from an SVG
 * doesn't inherit the page's, and without them photo frames grow by their border and the headline runs out of its box.
 */
const BASE_CSS =
  '.card-root{line-height:1.5;-webkit-font-smoothing:antialiased}' +
  '.card-root *{box-sizing:border-box;margin:0;padding:0;border:0 solid}' +
  '.card-root img{display:block;vertical-align:middle;max-width:100%;height:auto}'

/** Each headline's words as the lines the browser broke them into; null when a single word is broken in two. */
function linesOf(text: HTMLElement): string[] | null {
  const node = text.firstChild
  if (text.childNodes.length !== 1 || node?.nodeType !== Node.TEXT_NODE) return null
  const range = document.createRange()
  const lines: string[] = []
  let top: number | null = null
  for (const m of (node.textContent ?? '').matchAll(/\S+/g)) {
    range.setStart(node, m.index)
    range.setEnd(node, m.index + m[0].length)
    const rects = [...range.getClientRects()]
    if (!rects.length || rects.some((r) => Math.abs(r.top - rects[0].top) > 1)) return null
    if (top === null || Math.abs(rects[0].top - top) > 1) lines.push(m[0])
    else lines[lines.length - 1] += ` ${m[0]}`
    top = rects[0].top
  }
  return lines
}

/** A copy of the card whose headlines keep the line breaks seen in the preview. */
function frozenCopy(card: HTMLElement): HTMLElement {
  const copy = card.cloneNode(true) as HTMLElement
  const targets = copy.querySelectorAll<HTMLElement>('[data-fit-text]')
  card.querySelectorAll<HTMLElement>('[data-fit-text]').forEach((el, i) => {
    const lines = linesOf(el)
    if (!lines) return
    targets[i].replaceChildren(
      ...lines.map((line) => {
        const row = document.createElement('span')
        row.style.cssText = 'display:block;white-space:nowrap'
        row.textContent = line
        return row
      }),
    )
  })
  return copy
}

/** The card element (at its real size) as a JPEG that looks like its preview. */
export async function cardToJpeg(card: HTMLElement, w: number, h: number, fontCss: string): Promise<Blob> {
  const xhtml = new XMLSerializer().serializeToString(frozenCopy(card))
  const style = `<style>${BASE_CSS}${fontCss.replace(/<\/?style/gi, '')}</style>`
  const svg =
    `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}">` +
    `<foreignObject x="0" y="0" width="${w}" height="${h}">` +
    `<div xmlns="http://www.w3.org/1999/xhtml" class="card-root" style="width:${w}px;height:${h}px;margin:0">${style}${xhtml}</div>` +
    `</foreignObject></svg>`
  const img = await loadImage(`data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`)
  // Give the embedded fonts a moment: some browsers draw the first frame before the fonts are ready.
  await new Promise((r) => setTimeout(r, 200))
  const canvas = document.createElement('canvas')
  canvas.width = w
  canvas.height = h
  const ctx = canvas.getContext('2d')!
  ctx.fillStyle = '#ffffff'
  ctx.fillRect(0, 0, w, h)
  ctx.drawImage(img, 0, 0, w, h)
  return new Promise<Blob>((resolve, reject) =>
    canvas.toBlob((b) => (b ? resolve(b) : reject(new Error('The card could not be saved as a picture.'))), 'image/jpeg', 0.92),
  )
}
