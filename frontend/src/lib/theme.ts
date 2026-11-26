import { createContext, useContext } from 'react'

export type ThemeMode = 'light' | 'dark' | 'system'
export type Resolved = 'light' | 'dark'

export const ThemeContext = createContext<{ mode: ThemeMode; resolved: Resolved; setMode: (m: ThemeMode) => void }>({
  mode: 'light',
  resolved: 'light',
  setMode: () => {},
})

export const useTheme = () => useContext(ThemeContext)

/** Real color values for libraries that can't read CSS variables (charts, toasts).
 * Keep in sync with the variables in index.css. */
const PALETTE = {
  light: {
    panel: '#ffffff', line: '#dcd9cd', lineSoft: '#e8e5db', ink: '#1f1e1d', muted: '#5e5d59', faint: '#8f8c83',
    accent: '#c15f3c', success: '#2f7d55', danger: '#b3412e', info: '#2f6fa8',
  },
  dark: {
    panel: '#30302e', line: '#4a4945', lineSoft: '#3e3d3a', ink: '#f4f3ee', muted: '#c2beb2', faint: '#8f8b81',
    accent: '#d97757', success: '#7bc29a', danger: '#e8866f', info: '#7fb2e5',
  },
} as const

export function usePalette() {
  return PALETTE[useTheme().resolved]
}
