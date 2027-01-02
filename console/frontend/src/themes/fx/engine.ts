/**
 * Runs one effect on one canvas: sizes it, keeps the pointer and the ripples, and draws at up to 30
 * frames a second while the tab is visible. With reduced motion it draws one still frame and neither
 * loops nor listens to the pointer. The ripple ring follows the Nebula backdrop (the CEO's game).
 */
import { contrast, parseHex, safeOpacity } from './contrast'
import { MAX_RIPPLES, RIPPLE_LIFE } from './effects/util'
import type { Effect, Paint, Ripple } from './types'

const FRAME_MS = 1000 / 30
const MAX_DPR = 1.5
/** Every theme colour used for text: greys, accent and status colours. `idle` and `unknown` only fill and outline. */
const TEXT_TOKENS = ['fg', 'fg-2', 'fg-3', 'fg-4', 'paused', 'accent', 'accent-strong', 'active', 'unranked', 'attention', 'running', 'review', 'done', 'ready', 'tool']

export interface Engine {
  /** A pulse for live activity, somewhere in the window. */
  pulse(): void
  /** A job finished. */
  finish(): void
  /** Whether anything is working now. */
  setBusy(busy: boolean): void
  stop(): void
}

export function startEngine(canvas: HTMLCanvasElement, effect: Effect, reducedMotion: boolean): Engine {
  const ctx = canvas.getContext('2d')
  if (!ctx) return { pulse: () => {}, finish: () => {}, setBusy: () => {}, stop: () => {} }

  const style = getComputedStyle(document.documentElement)
  const token = (name: string) => style.getPropertyValue(`--color-${name}`).trim()
  const ground = parseHex(token('canvas'))
  // 9:1 against black is a relative luminance of 0.4.
  const light = !!ground && contrast(ground, [0, 0, 0]) > 9
  const paint: Paint = { accent: token('accent'), strong: token('accent-strong'), glow: token('glow'), light }
  canvas.style.opacity = String(safeOpacity(token('canvas'), TEXT_TOKENS.map(token), [paint.accent, paint.strong, paint.glow]))

  const layer = document.createElement('canvas')
  let w = 0
  let h = 0
  let t = 0
  let pointer: { x: number; y: number } | null = null
  let ripples: Ripple[] = []
  let frame = 0
  let last: number | null = null
  let spent = 0
  let frames = 0
  let busy = false

  const render = (dt: number) => {
    ctx.globalAlpha = 1
    ctx.clearRect(0, 0, w, h)
    if (layer.width && layer.height) ctx.drawImage(layer, 0, 0, w, h)
    ripples = ripples.filter((r) => t - r.born < RIPPLE_LIFE)
    effect.draw(ctx, { w, h, t, dt, pointer, ripples, busy }, paint)
  }

  const resize = () => {
    w = window.innerWidth
    h = window.innerHeight
    const dpr = Math.min(window.devicePixelRatio || 1, MAX_DPR)
    for (const c of [canvas, layer]) {
      c.width = Math.round(w * dpr)
      c.height = Math.round(h * dpr)
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    const below = layer.getContext('2d')
    if (below) {
      below.setTransform(dpr, 0, 0, dpr, 0, 0)
      effect.layout(below, w, h, paint)
    }
    render(0)
  }

  const tick = (now: number) => {
    frame = window.requestAnimationFrame(tick)
    // The 1 ms allows for a frame that arrives a hair early.
    if (last !== null && now - last < FRAME_MS - 1) return
    const dt = last === null ? 0 : Math.min((now - last) / 1000, 0.1)
    last = now
    t += dt
    const start = performance.now()
    render(dt)
    // The average cost of a frame's drawing calls, readable in the browser's inspector.
    spent += performance.now() - start
    if (++frames === 60) {
      canvas.dataset.frameMs = (spent / frames).toFixed(2)
      spent = 0
      frames = 0
    }
  }

  const run = () => {
    if (!frame && !document.hidden) frame = window.requestAnimationFrame(tick)
  }
  const pause = () => {
    window.cancelAnimationFrame(frame)
    frame = 0
    last = null
  }

  const ripple = (x: number, y: number, strength: number) => {
    ripples = [...ripples, { x, y, born: t, strength }].slice(-MAX_RIPPLES)
    effect.burst?.(x, y, strength)
  }

  const onMove = (e: PointerEvent) => {
    pointer = { x: e.clientX, y: e.clientY }
  }
  const onDown = (e: PointerEvent) => {
    onMove(e)
    ripple(e.clientX, e.clientY, 1)
  }
  const onLeave = () => {
    pointer = null
  }
  const onVisibility = () => (document.hidden ? pause() : run())

  resize()
  window.addEventListener('resize', resize)
  if (!reducedMotion) {
    window.addEventListener('pointermove', onMove, { passive: true })
    // Capture, so a component that stops the event still makes a pulse.
    window.addEventListener('pointerdown', onDown, { passive: true, capture: true })
    document.documentElement.addEventListener('pointerleave', onLeave)
    document.addEventListener('visibilitychange', onVisibility)
    run()
  }

  return {
    pulse() {
      if (reducedMotion || document.hidden) return
      ripple(Math.random() * w, Math.random() * h, 0.7)
    },
    finish() {
      if (reducedMotion || document.hidden) return
      effect.finish?.()
    },
    setBusy(next) {
      busy = next
    },
    stop() {
      pause()
      window.removeEventListener('resize', resize)
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerdown', onDown, { capture: true })
      document.documentElement.removeEventListener('pointerleave', onLeave)
      document.removeEventListener('visibilitychange', onVisibility)
    },
  }
}
