import { clsx } from 'clsx'
import { Monitor, Moon, Sun } from 'lucide-react'
import { useTheme } from '../lib/theme'
import type { ThemeMode } from '../lib/theme'

const OPTIONS: { mode: ThemeMode; icon: typeof Sun; label: string }[] = [
  { mode: 'light', icon: Sun, label: 'Light theme' },
  { mode: 'dark', icon: Moon, label: 'Dark theme' },
  { mode: 'system', icon: Monitor, label: 'Match system theme' },
]

export function ThemeToggle({ className }: { className?: string }) {
  const { mode, setMode } = useTheme()
  return (
    <div role="radiogroup" aria-label="Theme" className={clsx('flex rounded-lg border border-line bg-panel p-0.5', className)}>
      {OPTIONS.map((o) => (
        <button
          key={o.mode}
          role="radio"
          aria-checked={mode === o.mode}
          aria-label={o.label}
          title={o.label}
          onClick={() => setMode(o.mode)}
          className={clsx(
            'grid size-7 place-items-center rounded-md transition-colors',
            mode === o.mode ? 'bg-panel-2 text-accent' : 'text-faint hover:text-ink',
          )}
        >
          <o.icon className="size-3.5" />
        </button>
      ))}
    </div>
  )
}
