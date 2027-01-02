/**
 * Titan cockpit: a head-up display of our own shapes. Range arcs and tick marks in the information
 * colour, a targeting bracket that follows the pointer lazily, and a drop streak when a job finishes.
 */
import type { Effect, Paint } from '../types'
import { RIPPLE_LIFE, RIPPLE_SPEED, clamp01, seeded } from './util'

/** How quickly the bracket closes on the pointer, per second. */
const FOLLOW = 3
const BRACKET = 26
const ARM = 10
/** Seconds: the fall, then the landing ring. */
const FALL = 0.7
const LAND = 0.9
const MAX_DROPS = 3

interface Drop {
  x: number
  born: number
}

export function cockpit(): Effect {
  const random = seeded(2014)
  let bracket: { x: number; y: number } | null = null
  let drops: Drop[] = []
  let pending = 0

  return {
    layout(ctx, w, h, paint: Paint) {
      const cx = w / 2
      const cy = h * 1.05
      ctx.strokeStyle = paint.glow
      ctx.lineWidth = 1
      // Range arcs with tick marks, rising from below the screen.
      ctx.globalAlpha = 0.45
      for (let r = 160; r < h; r += 160) {
        ctx.beginPath()
        ctx.arc(cx, cy, r, Math.PI * 1.15, Math.PI * 1.85)
        ctx.stroke()
        ctx.beginPath()
        for (let i = 0; i <= 14; i++) {
          const a = Math.PI * (1.15 + i * 0.05)
          const len = i % 7 === 0 ? 12 : 5
          ctx.moveTo(cx + Math.cos(a) * r, cy + Math.sin(a) * r)
          ctx.lineTo(cx + Math.cos(a) * (r + len), cy + Math.sin(a) * (r + len))
        }
        ctx.stroke()
      }
      // Side scales.
      ctx.beginPath()
      for (let y = h * 0.25; y <= h * 0.75; y += 16) {
        const len = Math.round((y - h * 0.25) / 16) % 5 === 0 ? 14 : 7
        ctx.moveTo(18, y)
        ctx.lineTo(18 + len, y)
        ctx.moveTo(w - 18, y)
        ctx.lineTo(w - 18 - len, y)
      }
      ctx.stroke()
      // The helmet's frame: cut corners.
      ctx.globalAlpha = 0.7
      ctx.lineWidth = 2
      ctx.beginPath()
      for (const [x, y, sx, sy] of [[8, 8, 1, 1], [w - 8, 8, -1, 1], [8, h - 8, 1, -1], [w - 8, h - 8, -1, -1]] as const) {
        ctx.moveTo(x, y + sy * 90)
        ctx.lineTo(x, y + sy * 24)
        ctx.lineTo(x + sx * 24, y)
        ctx.lineTo(x + sx * 90, y)
      }
      ctx.stroke()
    },

    finish() {
      pending = Math.min(pending + 1, MAX_DROPS)
    },

    draw(ctx, scene, paint) {
      const { w, h, t, dt, pointer } = scene
      const goal = pointer ?? { x: w / 2, y: h / 2 }
      if (!bracket) bracket = { x: w / 2, y: h / 2 }
      const k = 1 - Math.exp(-FOLLOW * dt)
      bracket.x += (goal.x - bracket.x) * k
      bracket.y += (goal.y - bracket.y) * k

      // The bracket closes in a little once it has caught up.
      const size = BRACKET + Math.min(18, Math.hypot(goal.x - bracket.x, goal.y - bracket.y) / 8)
      ctx.strokeStyle = paint.accent
      ctx.lineWidth = 2
      ctx.globalAlpha = pointer ? 1 : 0.5
      ctx.beginPath()
      for (const [sx, sy] of [[-1, -1], [1, -1], [1, 1], [-1, 1]] as const) {
        const x = bracket.x + sx * size
        const y = bracket.y + sy * size
        ctx.moveTo(x - sx * ARM, y)
        ctx.lineTo(x, y)
        ctx.lineTo(x, y - sy * ARM)
      }
      ctx.stroke()
      ctx.fillStyle = paint.strong
      ctx.fillRect(bracket.x - 1.5, bracket.y - 1.5, 3, 3)

      // A click pings a range ring.
      ctx.strokeStyle = paint.glow
      ctx.lineWidth = 1.5
      for (const r of scene.ripples) {
        const age = t - r.born
        ctx.globalAlpha = clamp01(1 - age / RIPPLE_LIFE) * r.strength
        ctx.beginPath()
        ctx.arc(r.x, r.y, age * RIPPLE_SPEED * r.strength * 0.5, 0, Math.PI * 2)
        ctx.stroke()
      }

      for (; pending > 0; pending--) drops.push({ x: w * (0.1 + random() * 0.8), born: t })
      drops = drops.filter((d) => t - d.born < FALL + LAND).slice(-MAX_DROPS)
      const ground = h * 0.86
      for (const d of drops) {
        const age = t - d.born
        if (age < FALL) {
          const y = ground * (age / FALL) ** 2
          ctx.fillStyle = paint.accent
          ctx.globalAlpha = 0.5
          ctx.fillRect(d.x - 2, Math.max(0, y - 260), 4, Math.min(y, 260))
          ctx.fillStyle = paint.strong
          ctx.globalAlpha = 1
          ctx.fillRect(d.x - 5, y - 12, 10, 16)
        } else {
          const land = (age - FALL) / LAND
          ctx.strokeStyle = paint.accent
          ctx.lineWidth = 2
          ctx.globalAlpha = clamp01(1 - land)
          ctx.beginPath()
          ctx.ellipse(d.x, ground, 20 + land * 160, 6 + land * 36, 0, 0, Math.PI * 2)
          ctx.stroke()
        }
      }
    },
  }
}
