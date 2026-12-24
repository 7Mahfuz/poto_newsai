import type { NewsStream } from './types'

/** The three news lists: what their pages are called and where they are. */
export const STREAM: Record<NewsStream, { review: string; path: string; desk: string; deskPath: string; list: string }> = {
  p24: { review: 'Potomac24 News Review', path: '/queue', desk: 'Potomac24 Daily Desk', deskPath: '/desk', list: 'the Potomac24 list' },
  medtech: { review: 'MedTech News Review', path: '/medtech-news', desk: 'MedTech Daily Desk', deskPath: '/medtech-news/desk', list: 'the Maryland MedTech list' },
  general: { review: 'General News Review', path: '/general', desk: 'General Daily Desk', deskPath: '/general/desk', list: 'the General News websites' },
}

/** An older draft or a server that doesn't know the list yet: Potomac24. */
export const streamOf = (stream?: string | null) => STREAM[(stream ?? 'p24') as NewsStream] ?? STREAM.p24
