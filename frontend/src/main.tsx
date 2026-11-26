import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { Toaster } from 'sonner'
import App from './App'
import { ConfirmProvider } from './components/ConfirmDialog'
import './index.css'
import { ThemeProvider, usePalette, useTheme } from './lib/theme'

const queryClient = new QueryClient({
  defaultOptions: {
    queries: { staleTime: 15_000, retry: (count, err) => count < 2 && !(err as { status?: number }).status?.toString().startsWith('4') },
  },
})

function ThemedToaster() {
  const { resolved } = useTheme()
  const p = usePalette()
  return (
    <Toaster
      theme={resolved}
      position="bottom-right"
      toastOptions={{ style: { background: p.panel, border: `1px solid ${p.line}`, color: p.ink, fontFamily: 'Instrument Sans' } }}
    />
  )
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ThemeProvider>
      <QueryClientProvider client={queryClient}>
        <BrowserRouter>
          <ConfirmProvider>
            <App />
          </ConfirmProvider>
          <ThemedToaster />
        </BrowserRouter>
      </QueryClientProvider>
    </ThemeProvider>
  </StrictMode>,
)
