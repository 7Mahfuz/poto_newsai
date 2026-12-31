import { clsx } from 'clsx'
import { Coffee, Leaf, Monitor, Moon, Sun } from 'lucide-react'
import { useTheme } from '../lib/theme'
import type { ThemeMode } from '../lib/theme'
import { Tip } from './Tooltip'

const OPTIONS: { mode: ThemeMode; icon: typeof Sun; label: string; desc: string }[] = [
  { mode: 'light', icon: Sun, label: 'Potomac24 theme', desc: 'The look of potomac24.com: white, black and the site blue.' },
  { mode: 'claude', icon: Coffee, label: 'Claude theme', desc: 'The older look: warm ivory paper, clay accent and rounded corners.' },
  { mode: 'leaf', icon: Leaf, label: 'Leaf theme', desc: 'Soft green, light and easy on the eyes for long reading.' },
  { mode: 'dark', icon: Moon, label: 'Dark theme', desc: 'The dark mode of potomac24.com, easier on the eyes at night.' },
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
              'size-7 place-items-center rounded-md transition-colors',
              o.mode === 'system' ? 'hidden sm:grid' : 'grid', // on phones it is in Settings only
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
