import { useEffect, useRef, useState } from 'react'

/** A seconds counter for long AI steps ("Rewriting… 42s"): start() when the step begins, stop() when it ends. */
export function useSeconds() {
  const [value, setValue] = useState(0)
  const timer = useRef<number | null>(null)
  useEffect(() => () => {
    if (timer.current) window.clearInterval(timer.current)
  }, [])
  return {
    value,
    start: () => {
      setValue(0)
      if (timer.current) window.clearInterval(timer.current)
      const t0 = Date.now()
      timer.current = window.setInterval(() => setValue(Math.round((Date.now() - t0) / 1000)), 1000)
    },
    stop: () => {
      if (timer.current) window.clearInterval(timer.current)
      timer.current = null
    },
  }
}
