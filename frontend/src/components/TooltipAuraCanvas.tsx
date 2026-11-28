import { useEffect, useRef } from 'react'
import { createTooltipAuraScene } from './tooltipAuraScene'
import type { TooltipAuraSceneHandle, TooltipAuraTarget } from './tooltipAuraScene'

export function TooltipAuraCanvas({
  target,
  onUnsupported,
}: {
  target: TooltipAuraTarget
  onUnsupported?: () => void
}) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const sceneRef = useRef<TooltipAuraSceneHandle | null>(null)
  const targetRef = useRef(target)
  targetRef.current = target
  const unsupportedRef = useRef(onUnsupported)
  unsupportedRef.current = onUnsupported

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    const media = window.matchMedia('(prefers-reduced-motion: reduce)')
    try {
      const handle = createTooltipAuraScene(canvas)
      handle.setReducedMotion(media.matches)
      handle.setTarget(targetRef.current)
      sceneRef.current = handle

      const onResize = () => handle.resize(window.innerWidth, window.innerHeight, window.devicePixelRatio || 1)
      const onMotion = () => handle.setReducedMotion(media.matches)

      window.addEventListener('resize', onResize)
      media.addEventListener('change', onMotion)

      return () => {
        window.removeEventListener('resize', onResize)
        media.removeEventListener('change', onMotion)
        handle.dispose()
        sceneRef.current = null
      }
    } catch {
      unsupportedRef.current?.()
      return undefined
    }
  }, [])

  useEffect(() => {
    sceneRef.current?.setTarget(target)
  }, [target])

  return <canvas ref={canvasRef} aria-hidden className="pointer-events-none fixed inset-0 h-full w-full" />
}

export default TooltipAuraCanvas
