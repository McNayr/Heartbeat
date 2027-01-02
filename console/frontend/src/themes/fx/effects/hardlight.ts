/**
 * The halo theme: an energy shield. A faint hexagonal field with a slow shimmer, faint angular
 * glyph lines (our own shapes, generated here), a flare where the pointer passes, and a shield hit
 * that spreads from a click.
 */
import type { Effect, Paint } from '../types'
import { clamp01, seeded, wave } from './util'

const RADIUS = 26
const STEP_X = RADIUS * Math.sqrt(3)
const STEP_Y = RADIUS * 1.5
const REACH = 140
/** How long a hex the pointer left keeps glowing, seconds. */
const COOL = 0.7

interface Cell {
  x: number
  y: number
  phase: number
  heat: number
}

function hex(ctx: CanvasRenderingContext2D, x: number, y: number, r: number): void {
  for (let i = 0; i < 6; i++) {
    const a = (Math.PI / 3) * i + Math.PI / 6
    if (i === 0) ctx.moveTo(x + Math.cos(a) * r, y + Math.sin(a) * r)
    else ctx.lineTo(x + Math.cos(a) * r, y + Math.sin(a) * r)
  }
  ctx.closePath()
}

export function hardlight(): Effect {
  let cells: Cell[] = []

  return {
    layout(ctx, w, h, paint: Paint) {
      const random = seeded(2552)
      cells = []
      for (let j = 0; j * STEP_Y < h + RADIUS; j++) {
        for (let i = 0; i * STEP_X < w + STEP_X; i++) {
          cells.push({ x: i * STEP_X + (j % 2 ? STEP_X / 2 : 0), y: j * STEP_Y, phase: random() * Math.PI * 2, heat: 0 })
        }
      }
      ctx.strokeStyle = paint.glow
      ctx.globalAlpha = 0.45
      ctx.lineWidth = 1
      ctx.beginPath()
      for (const c of cells) hex(ctx, c.x, c.y, RADIUS - 1)
      ctx.stroke()

      // Glyph lines: runs with 45 degree bends, ending in a ring.
      ctx.strokeStyle = paint.accent
      ctx.globalAlpha = 0.7
      const runs = Math.ceil((w * h) / 130000)
      for (let n = 0; n < runs; n++) {
        let x = random() * w
        let y = random() * h
        let heading = (Math.floor(random() * 8) * Math.PI) / 4
        ctx.beginPath()
        ctx.moveTo(x, y)
        for (let leg = 0; leg < 4; leg++) {
          const length = 30 + random() * 90
          x += Math.cos(heading) * length
          y += Math.sin(heading) * length
          ctx.lineTo(x, y)
          heading += ((random() < 0.5 ? -1 : 1) * Math.PI) / 4
        }
        ctx.stroke()
        ctx.beginPath()
        ctx.arc(x, y, 6, 0, Math.PI * 2)
        ctx.stroke()
      }
    },

    draw(ctx, scene, paint) {
      const { t, dt, pointer } = scene
      ctx.fillStyle = paint.glow
      ctx.strokeStyle = paint.strong
      ctx.lineWidth = 1.5
      for (const c of cells) {
        const near = pointer ? clamp01(1 - Math.hypot(c.x - pointer.x, c.y - pointer.y) / REACH) : 0
        c.heat = Math.max(near, c.heat - dt / COOL)
        const lit = Math.min(1, c.heat + wave(scene, c.x, c.y))
        // The slow shimmer: a few cells at a time breathe.
        const shimmer = Math.max(0, Math.sin(t * 0.5 + c.phase + c.x * 0.004) - 0.85)
        const fill = shimmer * 1.6 + lit * 0.5
        if (fill > 0.02) {
          ctx.globalAlpha = clamp01(fill)
          ctx.beginPath()
          hex(ctx, c.x, c.y, RADIUS - 3)
          ctx.fill()
        }
        if (lit > 0.08) {
          ctx.globalAlpha = lit
          ctx.beginPath()
          hex(ctx, c.x, c.y, RADIUS - 2)
          ctx.stroke()
        }
      }
    },
  }
}
