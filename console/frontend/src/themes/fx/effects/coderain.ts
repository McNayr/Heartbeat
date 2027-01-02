/**
 * The grid-dillinger theme: falling code over scanlines. The
 * pointer pushes the columns apart; a click or activity tears the rows it passes. Characters are plain
 * hex digits in the system's monospace font, drawn once into a sprite strip.
 */
import type { Effect, Paint } from '../types'
import { clamp01, seeded, wave } from './util'

const GLYPHS = '0123456789ABCDEF<>/\\|=+:'
const COLUMN = 26
const ROW = 16
const LENGTH = 9
const REACH = 130

interface Drop {
  x: number
  y: number
  speed: number
  seed: number
}

export function coderain(): Effect {
  const random = seeded(2025)
  let drops: Drop[] = []
  let normal: HTMLCanvasElement | null = null
  let hot: HTMLCanvasElement | null = null

  const strip = (colour: string) => {
    const canvas = document.createElement('canvas')
    canvas.width = GLYPHS.length * ROW
    canvas.height = ROW
    const ctx = canvas.getContext('2d')
    if (!ctx) return null
    ctx.fillStyle = colour
    ctx.font = '12px monospace'
    ctx.textBaseline = 'middle'
    ctx.textAlign = 'center'
    for (let i = 0; i < GLYPHS.length; i++) ctx.fillText(GLYPHS[i]!, i * ROW + ROW / 2, ROW / 2)
    return canvas
  }

  return {
    layout(ctx, w, h, paint: Paint) {
      normal = strip(paint.accent)
      hot = strip(paint.strong)
      drops = Array.from({ length: Math.ceil(w / COLUMN) }, (_, i) => ({
        x: i * COLUMN + COLUMN / 2,
        y: random() * h,
        speed: 30 + random() * 70,
        seed: Math.floor(random() * 997),
      }))
      ctx.fillStyle = paint.accent
      ctx.globalAlpha = 0.3
      for (let y = 0; y < h; y += 4) ctx.fillRect(0, y, w, 1)
    },

    draw(ctx, scene, paint) {
      const { t, dt, h, w, pointer } = scene
      if (!normal || !hot) return
      for (const d of drops) {
        d.y += d.speed * dt
        if (d.y - LENGTH * ROW > h) d.y = 0
        for (let i = 0; i < LENGTH; i++) {
          let y = d.y - i * ROW
          if (y < -ROW || y > h) continue
          let x = d.x
          let near = 0
          if (pointer) {
            const dx = x - pointer.x
            near = clamp01(1 - Math.hypot(dx, y - pointer.y) / REACH)
            x += (dx < 0 ? -1 : 1) * near * near * 22
          }
          const lit = wave(scene, x, y)
          if (lit > 0.05) {
            x += Math.sin(y * 0.4 + t * 40) * lit * 12
            y += lit * 4
          }
          // The character changes a few times a second, faster near the pointer.
          const glyph = (d.seed + i * 7 + Math.floor(t * (near > 0 ? 14 : 2))) % GLYPHS.length
          const bright = i === 0 || near > 0.25 || lit > 0.2
          ctx.globalAlpha = clamp01((1 - i / LENGTH) * 0.6 + near + lit)
          ctx.drawImage(bright ? hot : normal, glyph * ROW, 0, ROW, ROW, x - ROW / 2, y - ROW / 2, ROW, ROW)
        }
      }
      // A scan bar rolling down the screen.
      ctx.fillStyle = paint.glow
      ctx.globalAlpha = 0.2
      ctx.fillRect(0, ((t * 90) % (h + 120)) - 60, w, 3)
    },
  }
}
