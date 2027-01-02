/**
 * The grid-encom theme: a square grid whose lines light up in a trail
 * behind the pointer, light streaks that run the lines and turn at right angles, and a square
 * pulse from a click.
 */
import type { Effect, Paint, Scene } from '../types'
import { RIPPLE_LIFE, RIPPLE_SPEED, clamp01, seeded } from './util'

/** The Grid themes' CSS grid is 32px from the window's corner; these lines lie on it. */
const CELL = 32
const TRAIL_LIFE = 1.8
const MAX_TRAIL = 64
const CYCLES = 3
const MAX_CYCLES = 6
const CYCLE_SPEED = 240
const TAIL = 10

interface Segment {
  x1: number
  y1: number
  x2: number
  y2: number
  born: number
}

interface Cycle {
  /** Nodes passed, newest last, in cells. */
  path: Array<[number, number]>
  dx: number
  dy: number
  /** 0..1 of the way from the newest node to the next. */
  along: number
  /** Seconds left, Infinity for the resident cycles. */
  life: number
}

export function gridtrail(): Effect {
  const random = seeded(1982)
  let cols = 0
  let rows = 0
  let trail: Segment[] = []
  let last: [number, number] | null = null
  let cycles: Cycle[] = []

  const spawn = (cx: number, cy: number, life: number): Cycle => {
    const horizontal = random() < 0.5
    const dir = random() < 0.5 ? -1 : 1
    return { path: [[cx, cy]], dx: horizontal ? dir : 0, dy: horizontal ? 0 : dir, along: 0, life }
  }

  const advance = (c: Cycle, dt: number) => {
    c.life -= dt
    c.along += (CYCLE_SPEED * dt) / CELL
    while (c.along >= 1) {
      c.along -= 1
      const [x, y] = c.path[c.path.length - 1]!
      const nx = x + c.dx
      const ny = y + c.dy
      c.path.push([nx, ny])
      if (c.path.length > TAIL) c.path.shift()
      const leaving = nx + c.dx < 0 || nx + c.dx > cols || ny + c.dy < 0 || ny + c.dy > rows
      if (leaving || random() < 0.14) {
        const turn = random() < 0.5 ? -1 : 1
        ;[c.dx, c.dy] = [c.dy * turn, c.dx * turn]
        if (nx + c.dx < 0 || nx + c.dx > cols || ny + c.dy < 0 || ny + c.dy > rows) [c.dx, c.dy] = [-c.dx, -c.dy]
      }
    }
  }

  const line = (ctx: CanvasRenderingContext2D, x1: number, y1: number, x2: number, y2: number) => {
    ctx.beginPath()
    ctx.moveTo(x1, y1)
    ctx.lineTo(x2, y2)
    ctx.stroke()
  }

  return {
    layout(ctx, w, h, paint: Paint) {
      cols = Math.ceil(w / CELL)
      rows = Math.ceil(h / CELL)
      trail = []
      last = null
      cycles = Array.from({ length: CYCLES }, () => spawn(Math.floor(random() * cols), Math.floor(random() * rows), Infinity))
      ctx.strokeStyle = paint.accent
      ctx.globalAlpha = 0.5
      ctx.lineWidth = 1
      ctx.beginPath()
      for (let i = 0; i <= cols; i++) {
        ctx.moveTo(i * CELL + 0.5, 0)
        ctx.lineTo(i * CELL + 0.5, h)
      }
      for (let j = 0; j <= rows; j++) {
        ctx.moveTo(0, j * CELL + 0.5)
        ctx.lineTo(w, j * CELL + 0.5)
      }
      ctx.stroke()
    },

    burst(x, y) {
      if (cycles.length < MAX_CYCLES) cycles.push(spawn(Math.round(x / CELL), Math.round(y / CELL), 2.5))
    },

    draw(ctx, scene: Scene, paint) {
      const { t, dt, pointer } = scene

      // The pointer's trail: the grid lines from its last node to its new one, turning once.
      if (pointer) {
        const node: [number, number] = [Math.round(pointer.x / CELL), Math.round(pointer.y / CELL)]
        if (last && (last[0] !== node[0] || last[1] !== node[1])) {
          trail.push({ x1: last[0], y1: last[1], x2: node[0], y2: last[1], born: t })
          trail.push({ x1: node[0], y1: last[1], x2: node[0], y2: node[1], born: t })
        }
        last = node
      } else last = null
      trail = trail.filter((s) => t - s.born < TRAIL_LIFE).slice(-MAX_TRAIL)
      ctx.strokeStyle = paint.strong
      ctx.lineWidth = 2
      for (const s of trail) {
        ctx.globalAlpha = clamp01(1 - (t - s.born) / TRAIL_LIFE)
        line(ctx, s.x1 * CELL, s.y1 * CELL, s.x2 * CELL, s.y2 * CELL)
      }

      for (const c of cycles) advance(c, dt)
      cycles = cycles.filter((c) => c.life > 0)
      for (const c of cycles) {
        const [hx, hy] = c.path[c.path.length - 1]!
        const head: [number, number] = [hx + c.dx * c.along, hy + c.dy * c.along]
        const points = [...c.path, head]
        for (let i = 1; i < points.length; i++) {
          ctx.globalAlpha = i / points.length
          ctx.strokeStyle = paint.accent
          line(ctx, points[i - 1]![0] * CELL, points[i - 1]![1] * CELL, points[i]![0] * CELL, points[i]![1] * CELL)
        }
        ctx.globalAlpha = 1
        ctx.fillStyle = paint.strong
        ctx.fillRect(head[0] * CELL - 3, head[1] * CELL - 3, 6, 6)
      }

      // A click's ring is square, snapped to the grid.
      ctx.strokeStyle = paint.strong
      for (const r of scene.ripples) {
        const age = t - r.born
        const reach = Math.round((age * RIPPLE_SPEED * r.strength) / CELL) * CELL
        const cx = Math.round(r.x / CELL) * CELL
        const cy = Math.round(r.y / CELL) * CELL
        ctx.globalAlpha = clamp01(1 - age / RIPPLE_LIFE) * r.strength
        ctx.strokeRect(cx - reach, cy - reach, reach * 2, reach * 2)
      }
    },
  }
}
