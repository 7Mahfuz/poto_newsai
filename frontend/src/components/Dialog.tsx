import { X } from 'lucide-react'
import { useEffect, useId, useRef } from 'react'
import type { ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { Tip } from './Tooltip'

/** A plain modal: title, close button, Esc closes. The content is only mounted while open. */
export function Dialog({ open, title, onClose, children }: { open: boolean; title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  const id = useId()
  useEffect(() => {
    const d = ref.current
    if (!d) return
    if (open && !d.open) {
      d.showModal()
      d.querySelector<HTMLElement>('input:not([hidden])')?.focus() // the first field, not the close button
    }
    if (!open && d.open) d.close()
  }, [open])
  return createPortal(
    <dialog
      ref={ref}
      onCancel={(e) => {
        e.preventDefault()
        onClose()
      }}
      aria-labelledby={id}
      className="m-auto max-h-[calc(100dvh-2rem)] w-[min(30rem,calc(100vw-2rem))] rounded-2xl border border-line bg-panel p-0 text-ink shadow-2xl backdrop:bg-black/45 backdrop:backdrop-blur-[2px] motion-safe:open:animate-dialog-in"
    >
      {open && (
        <div className="flex max-h-[calc(100dvh-2rem)] flex-col">
          <div className="flex items-start justify-between gap-4 border-b border-line-soft px-6 py-4">
            <h2 id={id} className="display min-w-0 truncate text-xl font-semibold">{title}</h2>
            <Tip tip={{ title: 'Close', description: 'Close without saving.', shortcut: 'Esc' }}>
              <button type="button" aria-label="Close" onClick={onClose} className="-mr-2 rounded-lg p-2 text-muted hover:bg-panel-2 hover:text-ink">
                <X className="size-5" />
              </button>
            </Tip>
          </div>
          {children}
        </div>
      )}
    </dialog>,
    document.body,
  )
}
