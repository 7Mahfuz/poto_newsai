import { Toaster } from 'sonner'
import { usePalette, useTheme } from '../lib/theme'

export function ThemedToaster() {
  const { resolved } = useTheme()
  const p = usePalette()
  return (
    <Toaster
      theme={resolved === 'dark' ? 'dark' : 'light'}
      position="bottom-right"
      closeButton
      toastOptions={{ style: { background: p.panel, border: `1px solid ${p.line}`, color: p.ink, fontFamily: 'var(--font-sans)' } }}
    />
  )
}
