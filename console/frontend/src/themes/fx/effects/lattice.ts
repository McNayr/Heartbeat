/**
 * The grid-ares theme: a red triangular lattice whose lines bend toward the pointer,
 * and break-up shards that scatter from a click or a burst of activity.
 */
import type { Effect, Paint } from '../types'
import { clamp01, seeded, wave } from './util'

const SIDE = 64
const HEIGHT = (SIDE * Math.sqrt(3)) / 2
const REACH = 170
const MAX_SHARDS = 96
const SHARD_LIFE = 1.6

interface Shard {
  x: number
  y: number
  vx: number
  vy: number
  angle: number
  spin: number
  size: number
  life: number
}

export function lattice(): Effect {
  const random = seeded(2077)
  let points: Array<Array<[number, number]>> = []
  let shards: Shard[] = []

  /** Every line from a point to its right-hand and lower neighbours. */
  const edges = (visit: (a: [number, number], b: [number, number]) => void) => {
    for (let j = 0; j < points.length; j++) {
      const row = points[j]!
      const below = points[j + 1]
      for (let i = 0; i < row.length; i++) {
        const a = row[i]!
        if (row[i + 1]) visit(a, row[i + 1]!)
        if (!below) continue
        const left = j % 2 === 0 ? i - 1 : i
        if (below[left]) visit(a, below[left]!)
        if (below[left + 1]) visit(a, below[left + 1]!)
      }
    }
  }

  return {
    layout(ctx, w, h, paint: Paint) {
      shards = []
      points = []
      for (let j = 0; j <= Math.ceil(h / HEIGHT) + 1; j++) {
        const shift = j % 2 === 0 ? 0 : SIDE / 2
        points.push(Array.from({ length: Math.ceil(w / SIDE) + 2 }, (_, i): [number, number] => [i * SIDE + shift - SIDE / 2, j * HEIGHT]))
      }
      ctx.strokeStyle = paint.accent
      ctx.globalAlpha = 0.5
      ctx.lineWidth = 1
      ctx.beginPath()
      edges((a, b) => {
        ctx.moveTo(a[0], a[1])
        ctx.lineTo(b[0], b[1])
      })
      ctx.stroke()
    },

    burst(x, y, strength) {
      const count = Math.round(28 * strength)
      for (let i = 0; i < count; i++) {
        const heading = random() * Math.PI * 2
        const speed = 60 + random() * 320
        shards.push({ x, y, vx: Math.cos(heading) * speed, vy: Math.sin(heading) * speed, angle: random() * 6.28, spin: (random() - 0.5) * 9, size: 4 + random() * 11, life: SHARD_LIFE })
      }
      if (shards.length > MAX_SHARDS) shards = shards.slice(-MAX_SHARDS)
    },

    draw(ctx, scene, paint) {
      const { dt, pointer } = scene

      const pull = (p: [number, number]): [number, number, number] => {
        let [x, y] = p
        let near = 0
        if (pointer) {
          near = clamp01(1 - Math.hypot(pointer.x - x, pointer.y - y) / REACH)
          x += (pointer.x - x) * near * near * 0.5
          y += (pointer.y - y) * near * near * 0.5
        }
        return [x, y, Math.min(1, near + wave(scene, p[0], p[1]))]
      }

      if (pointer || scene.ripples.length) {
        ctx.strokeStyle = paint.strong
        ctx.lineWidth = 1.5
        edges((a, b) => {
          // Skip lines no pointer or ring can reach, before doing any work on them.
          const mx = (a[0] + b[0]) / 2
          const my = (a[1] + b[1]) / 2
          const nearPointer = pointer && Math.abs(pointer.x - mx) < REACH && Math.abs(pointer.y - my) < REACH
          if (!nearPointer && (!scene.ripples.length || wave(scene, mx, my) < 0.08)) return
          const [ax, ay, al] = pull(a)
          const [bx, by, bl] = pull(b)
          const lit = Math.max(al, bl)
          if (lit < 0.05) return
          ctx.globalAlpha = lit
          ctx.beginPath()
          ctx.moveTo(ax, ay)
          ctx.lineTo(bx, by)
          ctx.stroke()
        })
      }

      ctx.fillStyle = paint.accent
      for (const s of shards) {
        s.life -= dt
        s.x += s.vx * dt
        s.y += s.vy * dt
        s.vx *= 1 - 1.8 * dt
        s.vy = s.vy * (1 - 1.8 * dt) + 90 * dt
        s.angle += s.spin * dt
        ctx.globalAlpha = clamp01(s.life / SHARD_LIFE)
        ctx.beginPath()
        for (let k = 0; k < 3; k++) {
          const a = s.angle + k * 2.1
          const r = k === 0 ? s.size : s.size * 0.6
          ctx.lineTo(s.x + Math.cos(a) * r, s.y + Math.sin(a) * r)
        }
        ctx.fill()
      }
      shards = shards.filter((s) => s.life > 0)
    },
  }
}
