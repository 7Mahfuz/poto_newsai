import { createContext, useContext } from 'react'

/** Light (warm ivory), Leaf (soft green, easy on the eyes) and Dark; "system" follows the OS light/dark setting. */
export type ThemeMode = 'light' | 'leaf' | 'dark' | 'system'
export type Resolved = 'light' | 'leaf' | 'dark'

/** Typefaces for the whole app. The first stack entries are loaded in index.html; the rest are fallbacks. */
export const FONT_CHOICES = [
  { id: 'default', label: 'NewsAI (default)', sans: null, display: null, sample: 'Instrument Sans' },
  { id: 'inter', label: 'Inter', sans: "'Inter', ui-sans-serif, system-ui, sans-serif", display: "'Inter', ui-sans-serif, system-ui, sans-serif", sample: 'Inter' },
  { id: 'readable', label: 'Atkinson Hyperlegible', sans: "'Atkinson Hyperlegible', ui-sans-serif, system-ui, sans-serif", display: "'Atkinson Hyperlegible', ui-sans-serif, system-ui, sans-serif", sample: 'Atkinson Hyperlegible' },
  { id: 'serif', label: 'Newsreader (serif)', sans: "'Newsreader', ui-serif, Georgia, serif", display: "'Newsreader', ui-serif, Georgia, serif", sample: 'Newsreader' },
  { id: 'system', label: 'System font', sans: "system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif", display: "system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif", sample: 'system-ui' },
] as const
export type FontId = (typeof FONT_CHOICES)[number]['id']

/** Text size scales the root font size, so every size in the app (text, spacing, icons in rem) follows it. */
export const TEXT_SIZES = [
  { id: 'small', label: 'Small', percent: 90 },
  { id: 'default', label: 'Default', percent: 100 },
  { id: 'large', label: 'Large', percent: 112.5 },
  { id: 'xlarge', label: 'Extra large', percent: 125 },
] as const
export type TextSizeId = (typeof TEXT_SIZES)[number]['id']

export const STORAGE = { theme: 'newsai.theme', font: 'newsai.font', size: 'newsai.textsize' } as const

export const isFontId = (v: unknown): v is FontId => FONT_CHOICES.some((f) => f.id === v)
export const isSizeId = (v: unknown): v is TextSizeId => TEXT_SIZES.some((s) => s.id === v)

/** Put a font and a text size on the page (the same thing index.html does before first paint). */
export function applyAppearance(font: FontId, size: TextSizeId) {
  const root = document.documentElement
  const f = FONT_CHOICES.find((c) => c.id === font)
  for (const [prop, value] of [['--font-sans', f?.sans], ['--font-display', f?.display]] as const) {
    if (value) root.style.setProperty(prop, value)
    else root.style.removeProperty(prop)
  }
  const pct = TEXT_SIZES.find((s) => s.id === size)?.percent ?? 100
  root.style.fontSize = pct === 100 ? '' : `${pct}%`
}

export const ThemeContext = createContext<{
  mode: ThemeMode
  resolved: Resolved
  setMode: (m: ThemeMode) => void
  font: FontId
  setFont: (f: FontId) => void
  textSize: TextSizeId
  setTextSize: (s: TextSizeId) => void
  /** Back to the default theme, font and size. */
  resetAppearance: () => void
}>({
  mode: 'light',
  resolved: 'light',
  setMode: () => {},
  font: 'default',
  setFont: () => {},
  textSize: 'default',
  setTextSize: () => {},
  resetAppearance: () => {},
})

export const useTheme = () => useContext(ThemeContext)

/** Real color values for libraries that can't read CSS variables (charts, toasts).
 * Keep in sync with the variables in index.css. */
const PALETTE = {
  light: {
    panel: '#ffffff', line: '#dcd9cd', lineSoft: '#e8e5db', ink: '#1f1e1d', muted: '#5e5d59', faint: '#8f8c83',
    accent: '#c15f3c', success: '#2f7d55', danger: '#b3412e', info: '#2f6fa8',
  },
  leaf: {
    panel: '#f8fbf2', line: '#c9d8b9', lineSoft: '#dbe7cd', ink: '#1d2a1b', muted: '#4a5b46', faint: '#6f806a',
    accent: '#3b7a4a', success: '#2a7a4a', danger: '#b3412e', info: '#2f6fa8',
  },
  dark: {
    panel: '#30302e', line: '#4a4945', lineSoft: '#3e3d3a', ink: '#f4f3ee', muted: '#c2beb2', faint: '#8f8b81',
    accent: '#d97757', success: '#7bc29a', danger: '#e8866f', info: '#7fb2e5',
  },
} as const

export function usePalette() {
  return PALETTE[useTheme().resolved]
}
