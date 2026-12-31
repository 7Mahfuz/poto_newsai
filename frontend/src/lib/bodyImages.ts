/**
 * Pictures an editor placed inside a story: markdown image lines in body_md, each a block of its own.
 *   ![what it shows](address "caption and credit")
 * The server reads the same lines (backend/app/services/body_images.py).
 */
export interface StoryPicture {
  url: string
  /** Shown under the picture: caption and credit. */
  caption: string
  alt: string
}

export type StoryBlock = { kind: 'text'; text: string } | ({ kind: 'picture' } & StoryPicture)

const LINE = /^[ \t]*!\[([^\]\n]*)\]\((\S+?)(?:[ \t]+"([^"\n]*)")?\)[ \t]*$/

/** Spaces, quotes and parentheses would break the markdown line. */
const safeUrl = (url: string) => url.replace(/[\s()<>"]/g, (c) => `%${c.charCodeAt(0).toString(16).toUpperCase().padStart(2, '0')}`)
const key = (url: string) => {
  try {
    return decodeURIComponent(url)
  } catch {
    return url
  }
}
export const samePicture = (a: string, b: string) => a === b || key(a) === key(b)

export function pictureLine(p: StoryPicture): string {
  const alt = p.alt.replace(/[[\]\s]+/g, ' ').trim()
  const caption = p.caption.replace(/"/g, '”').replace(/\s+/g, ' ').trim()
  return `![${alt}](${safeUrl(p.url)}${caption ? ` "${caption}"` : ''})`
}

/** The story as blocks: a paragraph, subhead, list or quote each, and the pictures between them. */
export function splitStory(body: string): StoryBlock[] {
  const out: StoryBlock[] = []
  const addText = (text: string) => {
    const last = out[out.length - 1]
    // An indented part belongs to the list item before it; quote lines stay in one box.
    if (last?.kind === 'text' && (/^[ \t]/.test(text) || (text.startsWith('>') && last.text.startsWith('>')))) last.text += `\n\n${text}`
    else out.push({ kind: 'text', text })
  }
  for (const part of body.replace(/\r\n/g, '\n').replace(/^\n+|\n+$/g, '').split(/\n(?:[ \t]*\n)+/)) {
    let lines: string[] = []
    const flush = () => {
      if (lines.some((l) => l.trim())) addText(lines.join('\n'))
      lines = []
    }
    for (const line of part.split('\n')) {
      const m = LINE.exec(line)
      if (m) {
        flush()
        out.push({ kind: 'picture', alt: m[1], url: m[2], caption: m[3] ?? '' })
      } else lines.push(line)
    }
    flush()
  }
  return out
}

export const joinStory = (blocks: StoryBlock[]) => blocks.map((b) => (b.kind === 'text' ? b.text : pictureLine(b))).join('\n\n')

/** Put pictures before block `at` (the number of blocks: at the end). */
export function insertPictures(body: string, at: number, pictures: StoryPicture[]): string {
  const blocks = splitStory(body)
  blocks.splice(Math.max(0, Math.min(at, blocks.length)), 0, ...pictures.map((p) => ({ kind: 'picture' as const, ...p })))
  return joinStory(blocks)
}

/** Move block `from` to the place before block `to` (counted before the move). */
export function movePicture(body: string, from: number, to: number): string {
  const blocks = splitStory(body)
  const [b] = blocks.splice(from, 1)
  if (b) blocks.splice(to > from ? to - 1 : to, 0, b)
  return joinStory(blocks)
}

/** The picture at `url` becomes the main one: its place in the story goes to the old main picture (null: to nothing). */
export function swapMain(body: string, url: string, old: StoryPicture | null): string {
  const blocks = splitStory(body)
  if (!blocks.some((b) => b.kind === 'picture' && samePicture(b.url, url))) return body
  let free = old && !blocks.some((b) => b.kind === 'picture' && samePicture(b.url, old.url)) ? old : null
  return joinStory(blocks.flatMap((b) => {
    if (b.kind !== 'picture' || !samePicture(b.url, url)) return [b]
    const put = free
    free = null
    return put ? [{ kind: 'picture' as const, ...put }] : []
  }))
}

/** Block numbers in rows: pictures next to each other share one (shown side by side), everything else has its own. */
export function storyRows(blocks: StoryBlock[]): number[][] {
  const rows: number[][] = []
  blocks.forEach((b, i) => {
    if (b.kind === 'picture' && blocks[i - 1]?.kind === 'picture') rows[rows.length - 1].push(i)
    else rows.push([i])
  })
  return rows
}

export const removePicture = (body: string, at: number) => joinStory(splitStory(body).filter((_, i) => i !== at))

export const setCaption = (body: string, at: number, caption: string) =>
  joinStory(splitStory(body).map((b, i) => (i === at && b.kind === 'picture' ? { ...b, caption } : b)))

export const storyPictures = (body: string | null | undefined): StoryPicture[] =>
  splitStory(body ?? '').flatMap((b) => (b.kind === 'picture' ? [{ url: b.url, caption: b.caption, alt: b.alt }] : []))

export const withoutPictures = (body: string) => {
  const blocks = splitStory(body)
  return blocks.some((b) => b.kind === 'picture') ? joinStory(blocks.filter((b) => b.kind === 'text')) : body
}

// ---- The text editor shows "[Picture 1: caption]" instead of a long address ----
const TOKEN = /^[ \t]*\[Picture (\d+)(?::[^\n]*)?\][ \t]*$/

export function toEditable(body: string): string {
  let n = 0
  return body.replace(/\r\n/g, '\n').split('\n').map((line) => {
    const m = LINE.exec(line)
    return m ? `[Picture ${++n}${m[3] || m[1] ? `: ${m[3] || m[1]}` : ''}]` : line
  }).join('\n')
}

/** The editor's text with its picture lines put back from `saved`, the body the editing started from. */
export function fromEditable(text: string, saved: string): string {
  const pictures = storyPictures(saved)
  if (!pictures.length) return text
  return text.split('\n').map((line) => {
    const p = pictures[Number(TOKEN.exec(line)?.[1]) - 1]
    return p ? `\n${pictureLine(p)}\n` : line
  }).join('\n').replace(/\n{3,}/g, '\n\n').trim()
}
