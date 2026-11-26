import { createContext, useContext } from 'react'
import type { ReactNode } from 'react'

export type ConfirmOptions = {
  title: string
  body?: ReactNode
  confirmLabel?: string
  cancelLabel?: string
  /** "danger" for destructive actions: red button, and Cancel gets the initial focus. */
  tone?: 'danger' | 'primary'
  /** A safer middle option (e.g. "Pause instead"). Runs its action and resolves the dialog as false. */
  alternative?: { label: string; onSelect: () => void }
}

export type ConfirmFn = (options: ConfirmOptions) => Promise<boolean>

export const ConfirmContext = createContext<ConfirmFn>(() => Promise.resolve(false))

/** `const confirm = useConfirm(); if (!(await confirm({ title: '…' }))) return` */
export const useConfirm = () => useContext(ConfirmContext)
