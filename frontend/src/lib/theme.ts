import { createContext, useContext } from 'react'

/** Light (the look of potomac24.com), Claude (the older warm look), Leaf (soft green, easy on the eyes) and Dark (the site's dark mode); "system" follows the OS light/dark setting. */
export type ThemeMode = 'light' | 'claude' | 'leaf' | 'dark' | 'system'
export type Resolved = 'light' | 'claude' | 'leaf' | 'dark'

/** Typefaces for the whole app. The first stack entries are loaded in index.html; the rest are fallbacks. */
export const FONT_CHOICES = [
  { id: 'default', label: "The theme's own (default)", sans: null, display: null, sample: 'Merriweather Sans' },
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
  // The site's body text is light (300); the other families read better at their regular weight.
  if (f?.sans) root.style.setProperty('--body-weight', '400')
  else root.style.removeProperty('--body-weight')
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
    panel: '#ffffff', line: '#bfbfbf', lineSoft: '#d9d9d9', ink: '#000000', muted: '#525252', faint: '#6b6b6b',
    accent: '#3d6884', success: '#2f7d55', danger: '#b3261e', info: '#2f6fa8',
  },
  claude: {
    panel: '#ffffff', line: '#dcd9cd', lineSoft: '#e8e5db', ink: '#1f1e1d', muted: '#5e5d59', faint: '#77746b',
    accent: '#b0522f', success: '#2f7d55', danger: '#b3412e', info: '#2f6fa8',
  },
  leaf: {
    panel: '#f8fbf2', line: '#b9caa7', lineSoft: '#cfdebf', ink: '#1d2a1b', muted: '#4a5b46', faint: '#5f7059',
    accent: '#3b7a4a', success: '#2a7a4a', danger: '#b3261e', info: '#2f6fa8',
  },
  dark: {
    panel: '#1f2328', line: '#4a4f55', lineSoft: '#383d43', ink: '#ffffff', muted: '#c0c3c6', faint: '#9a9ea3',
    accent: '#8fb6d0', success: '#7bc29a', danger: '#ff8a80', info: '#7fb2e5',
  },
} as const

export function usePalette() {
  return PALETTE[useTheme().resolved]
}
