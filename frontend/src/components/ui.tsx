import { clsx } from 'clsx'
import { ImageOff, LoaderCircle } from 'lucide-react'
import { useState } from 'react'
import type { ButtonHTMLAttributes, ImgHTMLAttributes, InputHTMLAttributes, ReactNode, Ref, SelectHTMLAttributes, TextareaHTMLAttributes } from 'react'
import { mediaUrl } from '../lib/api'
import type { TipProp } from '../lib/tooltipModel'
import type { ArticleStatus, Health } from '../lib/types'
import { Tip } from './Tooltip'

type Variant = 'primary' | 'ghost' | 'outline' | 'danger' | 'success'

function mergeDisabledReason(tip: TipProp | undefined, disabledReason?: string): TipProp | undefined {
  if (!tip) return undefined
  if (!disabledReason) return tip
  return typeof tip === 'string' ? { title: tip, disabledReason } : { ...tip, disabledReason }
}

export function Button({
  variant = 'outline',
  size = 'md',
  loading,
  icon,
  tip,
  disabledReason,
  className,
  children,
  disabled,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: Variant
  size?: 'sm' | 'md'
  loading?: boolean
  icon?: ReactNode
  tip?: TipProp
  disabledReason?: string
}) {
  const isDisabled = Boolean(disabled || loading)
  const resolvedTip = mergeDisabledReason(tip, disabledReason)
  const button = (
    <button
      {...rest}
      disabled={isDisabled}
      className={clsx(
        'inline-flex items-center justify-center gap-2 rounded-lg font-condensed font-semibold whitespace-nowrap transition-all duration-150',
        'disabled:cursor-not-allowed disabled:opacity-50 active:scale-[0.98]',
        size === 'sm' ? 'h-8 px-3 text-sm' : 'h-10 px-4 text-[0.9375rem]',
        variant === 'primary' && 'bg-accent text-on-accent hover:bg-accent-hover',
        variant === 'outline' && 'border border-line bg-panel text-ink hover:border-faint hover:bg-panel-2',
        variant === 'ghost' && 'text-muted hover:bg-panel-2 hover:text-ink',
        variant === 'danger' && 'border border-danger/30 bg-danger/10 text-danger hover:bg-danger/20',
        variant === 'success' && 'bg-success text-panel hover:opacity-90',
        className,
      )}
    >
      {loading ? <LoaderCircle className="size-4 animate-spin" /> : icon}
      {children}
    </button>
  )
  if (!resolvedTip) return button
  return (
    <Tip tip={resolvedTip} disabled={isDisabled} block={Boolean(className?.includes('w-full'))}>
      {button}
    </Tip>
  )
}

/** Remote news images break often (hotlink protection, expired URLs): show a quiet placeholder instead. */
export function SafeImg({ className, ...props }: ImgHTMLAttributes<HTMLImageElement>) {
  // Remember which address broke, so a new address (another image picked) gets its own try.
  const [brokenSrc, setBrokenSrc] = useState<string | null>(null)
  const broken = brokenSrc !== null && brokenSrc === props.src
  if (broken || !props.src)
    return (
      <span className={clsx('grid place-items-center bg-panel-2 text-faint', className)}>
        <ImageOff className="size-4" />
      </span>
    )
  return <img alt="" loading="lazy" {...props} src={mediaUrl(props.src as string)} className={className} onError={() => setBrokenSrc(props.src as string)} />
}

export function Card({ className, children }: { className?: string; children: ReactNode }) {
  return <div className={clsx('rounded-2xl border border-line bg-panel', className)}>{children}</div>
}

/** Small label above a title. */
export function Eyebrow({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={clsx('kicker', className)}>{children}</div>
}

/** Section title as on potomac24.com: blue dot, condensed capitals. */
export function BlockHeading({ children, className }: { children: ReactNode; className?: string }) {
  return <h2 className={clsx('block-heading', className)}>{children}</h2>
}

const inputBase =
  'w-full rounded-lg border border-line bg-panel px-3 text-sm text-ink placeholder:text-faint transition-colors focus:border-accent/60 focus:outline-none'

export function Input(props: InputHTMLAttributes<HTMLInputElement> & { ref?: Ref<HTMLInputElement> }) {
  return <input {...props} className={clsx(inputBase, 'h-10', props.className)} />
}

export function Textarea(props: TextareaHTMLAttributes<HTMLTextAreaElement> & { ref?: Ref<HTMLTextAreaElement> }) {
  return <textarea {...props} className={clsx(inputBase, 'py-2.5 leading-relaxed', props.className)} />
}

export function Select({ tip, ...props }: SelectHTMLAttributes<HTMLSelectElement> & { tip?: TipProp }) {
  const select = <select {...props} className={clsx(inputBase, 'h-10 appearance-none pr-8', props.className)} />
  return tip ? <Tip tip={tip} disabled={props.disabled} block>{select}</Tip> : select
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="block space-y-1.5">
      <span className="font-condensed text-[0.9375rem] font-semibold text-ink">{label}</span>
      {children}
      {hint && <span className="block text-xs text-faint">{hint}</span>}
    </label>
  )
}

export function Toggle({ checked, onChange, label, tip }: { checked: boolean; onChange: (v: boolean) => void; label: string; tip?: TipProp }) {
  const control = (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      onClick={() => onChange(!checked)}
      className={clsx('relative h-5 w-9 shrink-0 rounded-full transition-colors', checked ? 'bg-success' : 'bg-line')}
    >
      <span className={clsx('absolute top-0.5 size-4 rounded-full bg-white shadow-sm transition-all', checked ? 'left-[18px]' : 'left-0.5')} />
    </button>
  )
  return tip ? <Tip tip={tip}>{control}</Tip> : control
}

const STATUS_STYLE: Record<ArticleStatus, string> = {
  draft: 'text-accent bg-accent/10 border-accent/25',
  approved: 'text-success bg-success/10 border-success/25',
  published: 'text-info bg-info/10 border-info/25',
  rejected: 'text-danger bg-danger/10 border-danger/25',
}

export function StatusPill({ status, checked }: { status: ArticleStatus; checked?: boolean }) {
  return (
    <span className={clsx('inline-flex items-center gap-1.5 rounded-pill border px-2 py-0.5 font-condensed text-xs uppercase tracking-wide', STATUS_STYLE[status])}>
      <span className="size-1.5 rounded-full bg-current" />
      {status === 'draft' ? (checked ? 'checked' : 'in review') : status}
    </span>
  )
}

const HEALTH_COLOR: Record<Health, string> = {
  ok: 'bg-success',
  warning: 'bg-warning',
  error: 'bg-danger',
  unknown: 'bg-faint',
}

export function HealthDot({ health, pulse }: { health: Health; pulse?: boolean }) {
  return <span className={clsx('inline-block size-2 rounded-full', HEALTH_COLOR[health], pulse && 'animate-pulse-dot')} />
}

export function Chip({ children, className }: { children: ReactNode; className?: string }) {
  return <span className={clsx('inline-flex items-center rounded-md bg-panel-2 px-2 py-0.5 text-xs text-muted', className)}>{children}</span>
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={clsx('animate-pulse rounded-lg bg-panel-2/80', className)} />
}

export function Empty({ icon, title, children, action }: { icon: ReactNode; title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-line px-6 py-16 text-center">
      <div className="mb-4 grid size-12 place-items-center rounded-xl bg-panel-2 text-accent">{icon}</div>
      <h3 className="display text-xl font-semibold">{title}</h3>
      {children && <p className="mt-2 max-w-md text-sm text-muted">{children}</p>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  )
}

export function PageHeader({ eyebrow, title, children, actions }: { eyebrow: string; title: ReactNode; children?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="mb-8 flex flex-wrap items-end justify-between gap-4">
      <div>
        <Eyebrow>{eyebrow}</Eyebrow>
        <h1 className="display mt-2 text-3xl leading-tight sm:text-4xl">{title}</h1>
        {children && <p className="mt-2 max-w-2xl text-muted">{children}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </header>
  )
}

/** Originality meter: share of wording that is the AI's own (1.0 = nothing copied). */
export function OriginalityMeter({ score, compact }: { score: number | null; compact?: boolean }) {
  if (score === null) return <span className="font-condensed text-xs text-faint">—</span>
  const v = Math.round(score * 100)
  const color = v >= 88 ? 'var(--c-success)' : v >= 75 ? 'var(--c-warning)' : 'var(--c-danger)'
  return (
    <Tip tip={{ title: `${v}% original wording`, description: "Share of phrasing written fresh by AI rather than matching source passages." }}>
      <span className="inline-flex items-center gap-2">
        <span className={clsx('relative overflow-hidden rounded-full bg-line', compact ? 'h-1 w-10' : 'h-1.5 w-16')}>
          <span className="absolute inset-y-0 left-0 rounded-full" style={{ width: `${v}%`, background: color }} />
        </span>
        <span className="font-condensed text-xs" style={{ color }}>{v}%</span>
      </span>
    </Tip>
  )
}

/** Text on an AI picture: "No text" (the default) or "Add text" with the exact words to letter onto it.
 *  `value` null means no text; a string (possibly empty while typing) means the editor wants lettering. */
export function ImageTextOption({ value, onChange, disabled, hint }: {
  value: string | null
  onChange: (v: string | null) => void
  disabled?: boolean
  /** Extra note under the box, e.g. that the cover template already prints the title. */
  hint?: string
}) {
  const on = value !== null
  const choices = [
    { id: 'none', label: 'No text', active: !on, pick: () => onChange(null) },
    { id: 'text', label: 'Add text', active: on, pick: () => onChange(value ?? '') },
  ]
  return (
    <div className="space-y-1.5">
      <div className="flex items-center gap-2">
        <span className="text-xs text-muted">Text on the picture</span>
        <div role="radiogroup" aria-label="Text on the picture" className="flex gap-1">
          {choices.map((c) => (
            <button
              key={c.id}
              type="button"
              role="radio"
              aria-checked={c.active}
              disabled={disabled}
              onClick={c.pick}
              className={clsx(
                'h-7 rounded-md border px-2.5 text-[0.75rem] transition-colors disabled:opacity-50',
                c.active ? 'border-accent/50 bg-accent/10 font-medium text-accent' : 'border-line text-muted hover:border-faint hover:text-ink',
              )}
            >
              {c.label}
            </button>
          ))}
        </div>
      </div>
      {on && (
        <>
          <Input
            value={value}
            onChange={(e) => onChange(e.target.value)}
            maxLength={60}
            disabled={disabled}
            autoFocus
            placeholder='e.g. "Maryland Tech Week 2026"'
            aria-label="Words to write on the picture"
            className="h-9 text-sm"
          />
          <span className="block text-[0.6875rem] text-faint">
            {value.length}/60. Short words come out best. AI lettering can misspell, so check the picture before you use it.
            {hint ? ` ${hint}` : ''}
          </span>
        </>
      )}
    </div>
  )
}

/** Why a "make picture" button is disabled when "Add text" is on but nothing is typed (else undefined). */
export function imageTextMissing(value: string | null): string | undefined {
  return value !== null && value.trim().length === 0 ? 'Type the words to put on the picture, or choose "No text".' : undefined
}

/** What to send to the server: the trimmed words, or undefined for no text. */
export function imageTextToSend(value: string | null): string | undefined {
  const t = value?.trim()
  return t ? t : undefined
}
