import { useEffect } from 'react'
import { api } from './api'

/** Free Render sleeps after ~15 minutes without a request. */
export const KEEP_AWAKE_MS = 10 * 60_000

/**
 * While the app is open in a tab, ping the API's /api/health every 10 minutes so the free Render server doesn't
 * fall asleep (and the in-server hourly news run keeps going). Silent: a failed ping is simply tried again later.
 * Only works while a tab is open; when every tab is closed the server can still sleep.
 */
export function useKeepServerAwake() {
  useEffect(() => {
    const ping = () => {
      api.health().catch(() => {})
    }
    const timer = window.setInterval(ping, KEEP_AWAKE_MS)
    return () => window.clearInterval(timer)
  }, [])
}
