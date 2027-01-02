import { useEffect, useRef, useSyncExternalStore } from 'react'
import { useTheme } from '../theme'
import { useActivityPulse } from './activity'
import { startEngine, type Engine } from './engine'
import { useFxEnabled } from './prefs'
import { effectFor } from './registry'

const REDUCED_QUERY = '(prefers-reduced-motion: reduce)'

function subscribeMotion(listener: () => void): () => void {
  const media = window.matchMedia(REDUCED_QUERY)
  media.addEventListener('change', listener)
  return () => media.removeEventListener('change', listener)
}
const reducedSnapshot = () => window.matchMedia(REDUCED_QUERY).matches

/** One canvas behind the app, for the current theme's background effect. It takes no input. */
export function ReactiveBackground() {
  const { id, resolved } = useTheme()
  const enabled = useFxEnabled()
  const reduced = useSyncExternalStore(subscribeMotion, reducedSnapshot)
  const canvas = useRef<HTMLCanvasElement>(null)
  const engine = useRef<Engine | null>(null)
  const make = enabled ? effectFor(id) : null
  // Kept across themes: a new engine must know that agents are already working.
  const busy = useRef(false)

  useEffect(() => {
    if (!make || !canvas.current) return
    engine.current = startEngine(canvas.current, make(), reduced)
    engine.current.setBusy(busy.current)
    return () => {
      engine.current?.stop()
      engine.current = null
    }
    // `resolved`: the colours change with dark and light, so the effect is laid out again.
  }, [make, resolved, reduced])

  useActivityPulse(() => engine.current?.pulse(), {
    onFinish: () => engine.current?.finish(),
    onBusy: (next) => {
      busy.current = next
      engine.current?.setBusy(next)
    },
  })

  if (!make) return null
  return (
    <canvas
      // A canvas per theme and mode, so nothing of the last one is left on it.
      key={`${id} ${resolved}`}
      ref={canvas}
      aria-hidden
      data-testid="reactive-background"
      style={{ position: 'fixed', inset: 0, width: '100%', height: '100%', pointerEvents: 'none', zIndex: -1 }}
    />
  )
}
