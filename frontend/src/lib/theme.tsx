import { createContext, useContext, useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'

export type ThemeMode = 'light' | 'dark' | 'system'
type Resolved = 'light' | 'dark'

const KEY = 'newsai.theme'
const media = () => window.matchMedia('(prefers-color-scheme: dark)')

function readMode(): ThemeMode {
  try {
    const v = localStorage.getItem(KEY)
    if (v === 'light' || v === 'dark' || v === 'system') return v
  } catch {
    /* storage blocked */
  }
  return 'light' // default: the light, warm theme
}

const ThemeContext = createContext<{ mode: ThemeMode; resolved: Resolved; setMode: (m: ThemeMode) => void }>({
  mode: 'light',
  resolved: 'light',
  setMode: () => {},
})

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [mode, setModeState] = useState<ThemeMode>(readMode)
  const [systemDark, setSystemDark] = useState(() => media().matches)
  const resolved: Resolved = mode === 'system' ? (systemDark ? 'dark' : 'light') : mode

  useEffect(() => {
    const m = media()
    const onChange = () => setSystemDark(m.matches)
    m.addEventListener('change', onChange)
    return () => m.removeEventListener('change', onChange)
  }, [])

  useEffect(() => {
    document.documentElement.dataset.theme = resolved
  }, [resolved])

  const value = useMemo(
    () => ({
      mode,
      resolved,
      setMode: (m: ThemeMode) => {
        setModeState(m)
        try {
          localStorage.setItem(KEY, m)
        } catch {
          /* storage blocked: applies for this tab only */
        }
      },
    }),
    [mode, resolved],
  )
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>
}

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
