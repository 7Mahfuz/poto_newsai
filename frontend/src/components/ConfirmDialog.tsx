import { TriangleAlert } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { ConfirmContext } from '../lib/confirm'
import type { ConfirmOptions } from '../lib/confirm'
import { Button } from './ui'

type Pending = ConfirmOptions & { resolve: (ok: boolean) => void }

/**
 * App-wide confirmation dialog, replacing window.confirm(). Built on <dialog>, so the browser handles
 * focus trapping, Esc to cancel and the modal backdrop.
 */
export function ConfirmProvider({ children }: { children: ReactNode }) {
  const [pending, setPending] = useState<Pending | null>(null)
  const ref = useRef<HTMLDialogElement>(null)

  const confirm = useCallback(
    (options: ConfirmOptions) => new Promise<boolean>((resolve) => setPending({ ...options, resolve })),
    [],
  )

  useEffect(() => {
    const d = ref.current
    if (pending && d && !d.open) d.showModal()
  }, [pending])

  const close = (ok: boolean) => {
    pending?.resolve(ok)
    ref.current?.close()
    setPending(null)
  }

  const danger = pending?.tone === 'danger'
  return (
    <ConfirmContext.Provider value={confirm}>
      {children}
      <dialog
        ref={ref}
        onCancel={(e) => {
          e.preventDefault()
          close(false)
        }}
        onClick={(e) => {
          if (e.target === e.currentTarget) close(false) // click on the backdrop
        }}
        aria-labelledby="confirm-title"
        className="m-auto w-[min(28rem,calc(100vw-2rem))] rounded-2xl border border-line bg-panel p-0 text-ink shadow-2xl backdrop:bg-black/45 backdrop:backdrop-blur-[2px] motion-safe:open:animate-dialog-in"
      >
        {pending && (
          <div className="p-6">
            <div className="flex gap-4">
              {danger && (
                <span className="grid size-10 shrink-0 place-items-center rounded-full bg-danger/12 text-danger">
                  <TriangleAlert className="size-5" />
                </span>
              )}
              <div className="min-w-0">
                <h2 id="confirm-title" className="display text-xl font-semibold leading-tight">{pending.title}</h2>
                {pending.body && <div className="mt-2 space-y-2 text-sm leading-relaxed text-muted">{pending.body}</div>}
              </div>
            </div>
            <div className="mt-6 flex flex-col-reverse gap-2 sm:flex-row sm:items-center sm:justify-end">
              <Button
                variant="ghost"
                autoFocus={danger}
                tip={{ title: pending.cancelLabel ?? 'Cancel', description: 'Dismiss without making changes.', shortcut: 'Esc' }}
                onClick={() => close(false)}
              >
                {pending.cancelLabel ?? 'Cancel'}
              </Button>
              {pending.alternative && (
                <Button
                  variant="outline"
                  tip={{ title: pending.alternative.label, description: 'Use this alternative option instead.' }}
                  onClick={() => {
                    pending.alternative!.onSelect()
                    close(false)
                  }}
                >
                  {pending.alternative.label}
                </Button>
              )}
              <Button
                variant={danger ? 'danger' : 'primary'}
                autoFocus={!danger}
                tip={{
                  title: pending.confirmLabel ?? 'Confirm',
                  description: danger ? 'Proceed with this destructive action.' : 'Confirm and apply this change.',
                }}
                onClick={() => close(true)}
              >
                {pending.confirmLabel ?? 'Confirm'}
              </Button>
            </div>
          </div>
        )}
      </dialog>
    </ConfirmContext.Provider>
  )
}
