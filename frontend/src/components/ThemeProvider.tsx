import { useCallback, useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import { ThemeContext, STORAGE, applyAppearance, isFontId, isSizeId } from '../lib/theme'
import type { FontId, Resolved, TextSizeId, ThemeMode } from '../lib/theme'

const media = () => window.matchMedia('(prefers-color-scheme: dark)')

function read<T>(key: string, ok: (v: unknown) => v is T, fallback: T): T {
  try {
    const v = localStorage.getItem(key)
    if (ok(v)) return v
  } catch {
    /* storage blocked */
  }
  return fallback
}

function write(key: string, value: string | null) {
  try {
    if (value === null) localStorage.removeItem(key)
    else localStorage.setItem(key, value)
  } catch {
    /* storage blocked: applies for this tab only */
  }
}

const isMode = (v: unknown): v is ThemeMode => v === 'light' || v === 'claude' || v === 'leaf' || v === 'dark' || v === 'system'

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [mode, setModeState] = useState<ThemeMode>(() => read(STORAGE.theme, isMode, 'light')) // default: the look of potomac24.com
  const [font, setFontState] = useState<FontId>(() => read(STORAGE.font, isFontId, 'default'))
  const [textSize, setSizeState] = useState<TextSizeId>(() => read(STORAGE.size, isSizeId, 'default'))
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

  useEffect(() => {
    applyAppearance(font, textSize)
  }, [font, textSize])

  const setMode = useCallback((m: ThemeMode) => {
    setModeState(m)
    write(STORAGE.theme, m)
  }, [])
  const setFont = useCallback((f: FontId) => {
    setFontState(f)
    write(STORAGE.font, f)
  }, [])
  const setTextSize = useCallback((s: TextSizeId) => {
    setSizeState(s)
    write(STORAGE.size, s)
  }, [])
  const resetAppearance = useCallback(() => {
    setModeState('light')
    setFontState('default')
    setSizeState('default')
    write(STORAGE.theme, null)
    write(STORAGE.font, null)
    write(STORAGE.size, null)
  }, [])

  const value = useMemo(
    () => ({ mode, resolved, setMode, font, setFont, textSize, setTextSize, resetAppearance }),
    [mode, resolved, setMode, font, setFont, textSize, setTextSize, resetAppearance],
  )
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>
}
