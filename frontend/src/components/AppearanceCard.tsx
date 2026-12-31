import { clsx } from 'clsx'
import { RotateCcw } from 'lucide-react'
import { FONT_CHOICES, TEXT_SIZES, useTheme } from '../lib/theme'
import type { ThemeMode } from '../lib/theme'
import { Button, Card, BlockHeading } from './ui'

const THEMES: { mode: ThemeMode; label: string; hint: string; canvas: string; panel: string; accent: string }[] = [
  { mode: 'light', label: 'Potomac24', hint: 'The look of potomac24.com', canvas: '#eef3f6', panel: '#ffffff', accent: '#5280a0' },
  { mode: 'claude', label: 'Claude', hint: 'Warm ivory and clay', canvas: '#f4f3ee', panel: '#ffffff', accent: '#c15f3c' },
  { mode: 'leaf', label: 'Leaf', hint: 'Soft green, easy on the eyes', canvas: '#eaf1df', panel: '#f8fbf2', accent: '#3b7a4a' },
  { mode: 'dark', label: 'Dark', hint: "The site's dark mode", canvas: '#191c20', panel: '#4a4f55', accent: '#8fb6d0' },
  { mode: 'system', label: 'System', hint: 'Follows your device', canvas: 'linear-gradient(135deg,#eef3f6 50%,#191c20 50%)', panel: '#ffffff', accent: '#5280a0' },
]

/** Settings card: colour theme, typeface and text size for the whole web app. Saved in this browser. */
export function AppearanceCard() {
  const { mode, setMode, font, setFont, textSize, setTextSize, resetAppearance } = useTheme()
  const isDefault = mode === 'light' && font === 'default' && textSize === 'default'
  return (
    <Card className="space-y-5 p-5">
      <div className="flex items-center justify-between gap-2">
        <BlockHeading>Appearance</BlockHeading>
        <Button size="sm" variant="ghost" icon={<RotateCcw className="size-3.5" />} disabled={isDefault} onClick={resetAppearance}>
          Reset
        </Button>
      </div>

      <div>
        <span className="text-[0.8125rem] font-medium text-muted">Theme</span>
        <div role="radiogroup" aria-label="Theme" className="mt-1.5 grid grid-cols-2 gap-2">
          {THEMES.map((t) => (
            <button
              key={t.mode}
              type="button"
              role="radio"
              aria-checked={mode === t.mode}
              onClick={() => setMode(t.mode)}
              className={clsx(
                'flex items-center gap-2.5 rounded-lg border p-2 text-left transition-colors',
                mode === t.mode ? 'border-accent bg-accent/10' : 'border-line hover:border-faint',
              )}
            >
              <span aria-hidden className="relative h-9 w-9 shrink-0 overflow-hidden rounded-md border border-line" style={{ background: t.canvas }}>
                <span className="absolute bottom-1 left-1 h-3 w-5 rounded-sm" style={{ background: t.panel }} />
                <span className="absolute right-1 top-1 size-2 rounded-full" style={{ background: t.accent }} />
              </span>
              <span className="min-w-0">
                <span className={clsx('block text-sm', mode === t.mode ? 'font-medium text-accent' : 'text-ink')}>{t.label}</span>
                <span className="block truncate text-xs text-faint">{t.hint}</span>
              </span>
            </button>
          ))}
        </div>
      </div>

      <div>
        <span className="text-[0.8125rem] font-medium text-muted">Font</span>
        <div role="radiogroup" aria-label="Font" className="mt-1.5 space-y-1.5">
          {FONT_CHOICES.map((f) => (
            <button
              key={f.id}
              type="button"
              role="radio"
              aria-checked={font === f.id}
              onClick={() => setFont(f.id)}
              style={{ fontFamily: f.sans ?? (mode === 'claude' ? "'Instrument Sans', sans-serif" : "'Merriweather Sans', sans-serif") }}
              className={clsx(
                'flex w-full items-center justify-between gap-3 rounded-lg border px-3 py-2 text-left text-sm transition-colors',
                font === f.id ? 'border-accent bg-accent/10 text-accent' : 'border-line text-ink hover:border-faint',
              )}
            >
              <span>{f.label}</span>
              <span className="text-xs text-faint">Aa Bb 123</span>
            </button>
          ))}
        </div>
      </div>

      <div>
        <span className="text-[0.8125rem] font-medium text-muted">Text size</span>
        <div role="radiogroup" aria-label="Text size" className="mt-1.5 grid grid-cols-4 gap-2">
          {TEXT_SIZES.map((s) => (
            <button
              key={s.id}
              type="button"
              role="radio"
              aria-checked={textSize === s.id}
              onClick={() => setTextSize(s.id)}
              className={clsx(
                'h-9 rounded-lg border text-xs transition-colors',
                textSize === s.id ? 'border-accent bg-accent/10 font-medium text-accent' : 'border-line text-muted hover:text-ink',
              )}
            >
              {s.label}
            </button>
          ))}
        </div>
        <p className="mt-2 text-xs text-faint">Everything in the app grows or shrinks together. Saved in this browser only.</p>
      </div>
    </Card>
  )
}
