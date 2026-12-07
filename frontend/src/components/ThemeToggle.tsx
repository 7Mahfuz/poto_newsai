import { clsx } from 'clsx'
import { Leaf, Monitor, Moon, Sun } from 'lucide-react'
import { useTheme } from '../lib/theme'
import type { ThemeMode } from '../lib/theme'
import { Tip } from './Tooltip'

const OPTIONS: { mode: ThemeMode; icon: typeof Sun; label: string; desc: string }[] = [
  { mode: 'light', icon: Sun, label: 'Light theme', desc: 'Warm ivory paper palette for bright desks.' },
  { mode: 'leaf', icon: Leaf, label: 'Leaf theme', desc: 'Soft green, light and easy on the eyes for long reading.' },
  { mode: 'dark', icon: Moon, label: 'Dark theme', desc: 'Warm charcoal editorial palette.' },
  { mode: 'system', icon: Monitor, label: 'Match system theme', desc: 'Follow your operating system appearance.' },
]

export function ThemeToggle({ className }: { className?: string }) {
  const { mode, setMode } = useTheme()
  return (
    <div role="radiogroup" aria-label="Theme" className={clsx('flex rounded-lg border border-line bg-panel p-0.5', className)}>
      {OPTIONS.map((o) => (
        <Tip key={o.mode} tip={{ title: o.label, description: o.desc }}>
          <button
            role="radio"
            aria-checked={mode === o.mode}
            aria-label={o.label}
            onClick={() => setMode(o.mode)}
            className={clsx(
              'grid size-7 place-items-center rounded-md transition-colors',
              mode === o.mode ? 'bg-panel-2 text-accent' : 'text-faint hover:text-ink',
            )}
          >
            <o.icon className="size-3.5" />
          </button>
        </Tip>
      ))}
    </div>
  )
}
