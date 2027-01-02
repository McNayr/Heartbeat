/**
 * Chrome pirate: the view from a borrowed starship. A slow star field, a jump flash when a job
 * finishes, and a small four-point chrome glint where the user clicks. The still layer is hull plating.
 */
import type { Effect, Paint } from '../types'
import { clamp01, seeded } from './util'

/** Seconds the jump lasts, and the least time between two (a flash should not strobe). */
const JUMP = 1.1
const JUMP_GAP = 4
const GLINT = 0.8
const MAX_GLINTS = 5

interface Star {
  /** Direction from the centre, and how far out, 0..1. */
  angle: number
  far: number
  depth: number
}

export function starfield(): Effect {
  let stars: Star[] = []
  let glints: Array<{ x: number; y: number; born: number | null }> = []
  let jumped: number | null = null
  let pending = false
  let light = false

  return {
    layout(ctx, w, h, paint: Paint) {
      const random = seeded(1947)
      light = paint.light ?? false
      stars = Array.from({ length: Math.min(260, Math.ceil((w * h) / 7000)) }, () => ({
        angle: random() * Math.PI * 2,
        far: Math.sqrt(random()),
        depth: 0.3 + random() * 0.7,
      }))
      // Curved hull seams above and below, brushed with a few close lines.
      ctx.strokeStyle = paint.accent
      ctx.lineWidth = 1
      for (const [y, bend] of [[h * 0.08, -h * 0.1], [h * 0.92, h * 0.1]] as const) {
        for (let i = 0; i < 5; i++) {
          ctx.globalAlpha = i === 0 ? 0.6 : 0.18
          ctx.beginPath()
          ctx.moveTo(0, y + i * 3)
          ctx.quadraticCurveTo(w / 2, y + bend + i * 3, w, y + i * 3)
          ctx.stroke()
        }
      }
      // A little amber: a row of status lamps.
      ctx.fillStyle = paint.glow
      ctx.globalAlpha = 0.7
      for (let i = 0; i < 5; i++) ctx.fillRect(24 + i * 14, h - 20, 6, 3)
    },

    burst(x, y, strength) {
      // Clicks only; activity pulses are weaker.
      if (strength < 1) return
      glints = [...glints, { x, y, born: null }].slice(-MAX_GLINTS)
    },

    finish() {
      pending = true
    },

    draw(ctx, scene, paint) {
      const { w, h, t, dt } = scene
      if (pending && (jumped === null || t - jumped >= JUMP_GAP)) jumped = t
      pending = false
      const age = jumped === null ? JUMP : t - jumped
      // 0 at rest, rising to 1 halfway through a jump and back.
      const surge = age < JUMP ? Math.sin((age / JUMP) * Math.PI) : 0
      const reach = Math.hypot(w, h) / 2

      ctx.strokeStyle = paint.strong
      ctx.fillStyle = paint.accent
      for (const s of stars) {
        s.far += dt * s.depth * (0.006 + surge * 0.5)
        if (s.far > 1) s.far = 0.05
        const cos = Math.cos(s.angle)
        const sin = Math.sin(s.angle)
        const r = s.far * reach
        const x = w / 2 + cos * r
        const y = h / 2 + sin * r
        ctx.globalAlpha = s.depth * (light ? 0.6 : 1)
        if (surge > 0.05) {
          const tail = surge * s.depth * 90
          ctx.lineWidth = s.depth * 2
          ctx.beginPath()
          ctx.moveTo(x, y)
          ctx.lineTo(x - cos * tail, y - sin * tail)
          ctx.stroke()
        } else {
          const size = s.depth * 2.2
          ctx.fillRect(x - size / 2, y - size / 2, size, size)
        }
      }

      if (surge > 0) {
        ctx.fillStyle = paint.strong
        ctx.globalAlpha = surge ** 4 * 0.6
        ctx.fillRect(0, 0, w, h)
      }

      for (const g of glints) g.born ??= t
      glints = glints.filter((g) => t - g.born! < GLINT)
      for (const g of glints) {
        const life = (t - g.born!) / GLINT
        const size = 6 + Math.sin(life * Math.PI) * 18
        const turn = life * 0.8
        ctx.fillStyle = paint.strong
        ctx.globalAlpha = clamp01(1 - life)
        ctx.beginPath()
        for (let i = 0; i < 8; i++) {
          const a = turn + (Math.PI / 4) * i
          const r = i % 2 ? size * 0.18 : size
          if (i === 0) ctx.moveTo(g.x + Math.cos(a) * r, g.y + Math.sin(a) * r)
          else ctx.lineTo(g.x + Math.cos(a) * r, g.y + Math.sin(a) * r)
        }
        ctx.closePath()
        ctx.fill()
        ctx.fillStyle = paint.glow
        ctx.beginPath()
        ctx.arc(g.x, g.y, 2.5, 0, Math.PI * 2)
        ctx.fill()
      }
    },
  }
}
