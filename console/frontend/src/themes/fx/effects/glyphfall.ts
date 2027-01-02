/**
 * Code rain: glyphs that stay in their cells while light falls down the columns. They part around the
 * pointer and quicken while agents work. The glyphs are our own stroke shapes, made here from a seed.
 * On a light canvas it is nearly empty: a few grey columns, green only around the pointer.
 */
import type { Effect, Paint } from '../types'
import { clamp01, seeded, wave } from './util'

const GLYPHS = 32
const CELL = 18
const COLUMN = 20
const TRAIL = 14
/** No glyph is drawn closer to the pointer than this. */
const PART = 70
const BUSY_SPEED = 2.4

interface Column {
  x: number
  /** The head, in cells. */
  head: number
  speed: number
  seed: number
}

export function glyphfall(): Effect {
  let columns: Column[] = []
  let body: HTMLCanvasElement | null = null
  let head: HTMLCanvasElement | null = null
  let near: HTMLCanvasElement | null = null
  let light = false
  let pace = 1

  /** The same shapes in one colour: three strokes each between points of a 3 by 4 lattice. */
  const strip = (colour: string) => {
    const canvas = document.createElement('canvas')
    canvas.width = GLYPHS * CELL
    canvas.height = CELL
    const ctx = canvas.getContext('2d')
    if (!ctx) return null
    const shape = seeded(31)
    const px = () => 5 + Math.floor(shape() * 3) * 4
    const py = () => 3 + Math.floor(shape() * 4) * 4
    ctx.strokeStyle = colour
    ctx.lineWidth = 1.4
    ctx.beginPath()
    for (let i = 0; i < GLYPHS; i++) {
      let x = px()
      let y = py()
      for (let s = 0; s < 3; s++) {
        ctx.moveTo(i * CELL + x, y)
        // One end moves at a time, so strokes are straight up or across.
        if (s % 2) x = px()
        else y = py()
        ctx.lineTo(i * CELL + x, y)
      }
    }
    ctx.stroke()
    return canvas
  }

  return {
    layout(_ctx, w, h, paint: Paint) {
      light = paint.light ?? false
      body = strip(paint.glow)
      head = strip(light ? paint.glow : paint.strong)
      near = strip(paint.accent)
      const step = light ? COLUMN * 3 : COLUMN
      const random = seeded(1999)
      columns = Array.from({ length: Math.ceil(w / step) }, (_, i) => ({
        x: i * step + step / 2,
        head: random() * (h / CELL + TRAIL),
        speed: 5 + random() * 8,
        seed: Math.floor(random() * 997),
      }))
    },

    draw(ctx, scene) {
      const { t, dt, h, pointer } = scene
      if (!body || !head || !near) return
      pace += ((scene.busy ? BUSY_SPEED : 1) - pace) * (1 - Math.exp(-2 * dt))
      const rows = Math.ceil(h / CELL)
      const length = light ? TRAIL / 2 : TRAIL
      for (const c of columns) {
        c.head += c.speed * pace * dt
        if (c.head - length > rows) c.head = 0
        for (let i = 0; i < length; i++) {
          const row = Math.floor(c.head) - i
          if (row < 0 || row > rows) continue
          const y = row * CELL + CELL / 2
          let x = c.x
          let close = 0
          if (pointer) {
            const dx = x - pointer.x
            const dy = y - pointer.y
            close = clamp01(1 - Math.hypot(dx, dy) / (PART * 2))
            // Slide out to the edge of a clear circle around the pointer.
            const edge = PART * PART - dy * dy
            if (edge > 0) x = pointer.x + (dx < 0 ? -1 : 1) * Math.hypot(Math.sqrt(edge), dx)
          }
          const lit = wave(scene, x, y)
          // A cell keeps its glyph for a while, then swaps it.
          const glyph = (c.seed + row * 13 + Math.floor(t * 1.5 + row * 0.37)) % GLYPHS
          const sprite = close > 0.2 ? near : i === 0 || lit > 0.25 ? head : body
          ctx.globalAlpha = clamp01((1 - i / length) * 0.8 + close * 0.5 + lit)
          ctx.drawImage(sprite, glyph * CELL, 0, CELL, CELL, x - CELL / 2, y - CELL / 2, CELL, CELL)
        }
      }
    },
  }
}
