import { clsx } from 'clsx'
import { FileAudio, FileImage, FileText, NotebookPen, X } from 'lucide-react'
import { useEffect, useRef } from 'react'
import type { ReactNode } from 'react'
import { Tip } from '../../components/Tooltip'
import type { ItemKind } from '../../lib/workspace'

/** A centered dialog (native <dialog>: focus trap and Esc for free). */
export function Modal({
  open,
  title,
  onClose,
  children,
  wide,
}: {
  open: boolean
  title: ReactNode
  onClose: () => void
  children: ReactNode
  wide?: boolean
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const d = ref.current
    if (!d) return
    if (open && !d.open) d.showModal()
    if (!open && d.open) d.close()
  }, [open])
  return (
    <dialog
      ref={ref}
      onCancel={(e) => {
        if (e.target !== e.currentTarget) return // Esc in a window opened from this one closes only that one
        e.preventDefault()
        onClose()
      }}
      className={clsx(
        'm-auto max-h-[calc(100dvh-2rem)] rounded-2xl border border-line bg-panel p-0 text-ink shadow-2xl backdrop:bg-black/45 backdrop:backdrop-blur-[2px] motion-safe:open:animate-dialog-in',
        wide ? 'w-[min(56rem,calc(100vw-2rem))]' : 'w-[min(36rem,calc(100vw-2rem))]',
      )}
    >
      {open && (
        <div className="flex max-h-[calc(100dvh-2rem)] flex-col">
          <div className="flex items-start justify-between gap-4 border-b border-line-soft px-5 py-3.5">
            <h2 className="display min-w-0 truncate text-lg font-semibold">{title}</h2>
            <Tip tip={{ title: 'Close', shortcut: 'Esc' }}>
              <button type="button" aria-label="Close" onClick={onClose} className="-mr-2 rounded-lg p-1.5 text-muted hover:bg-panel-2 hover:text-ink">
                <X className="size-5" />
              </button>
            </Tip>
          </div>
          <div className="min-h-0 overflow-y-auto">{children}</div>
        </div>
      )}
    </dialog>
  )
}

export function KindIcon({ kind, className }: { kind: ItemKind; className?: string }) {
  const Icon = kind === 'image' ? FileImage : kind === 'transcript' ? FileAudio : kind === 'note' ? NotebookPen : FileText
  return <Icon className={clsx('size-4 shrink-0', className)} />
}


/** A small round icon button with a tooltip. */
export function IconButton({
  label,
  desc,
  onClick,
  children,
  disabled,
  disabledReason,
  danger,
}: {
  label: string
  desc?: string
  onClick: () => void
  children: ReactNode
  disabled?: boolean
  disabledReason?: string
  danger?: boolean
}) {
  return (
    <Tip tip={{ title: label, description: desc, disabledReason }} disabled={disabled}>
      <button
        type="button"
        aria-label={label}
        onClick={onClick}
        disabled={disabled}
        className={clsx(
          'grid size-7 shrink-0 place-items-center rounded-md text-faint transition-colors disabled:cursor-not-allowed disabled:opacity-40',
          danger ? 'hover:bg-danger/10 hover:text-danger' : 'hover:bg-panel-2 hover:text-ink',
        )}
      >
        {children}
      </button>
    </Tip>
  )
}
