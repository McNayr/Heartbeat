import type { Ripple, Scene } from '../types'

/** As the Nebula backdrop (the CEO's game): a ring's speed (px/s), half-width (px) and life (s). */
export const RIPPLE_SPEED = 700
export const RING_PX = 56
export const RIPPLE_LIFE = 1.6
export const MAX_RIPPLES = 8

/** How strongly the ripples' rings light the point (x, y), 0..1. */
export function wave(scene: Scene, x: number, y: number): number {
  let total = 0
  for (const r of scene.ripples) total += ringAt(r, scene.t, Math.hypot(x - r.x, y - r.y))
  return Math.min(total, 1)
}

function ringAt(r: Ripple, t: number, distance: number): number {
  const age = t - r.born
  if (age < 0 || age >= RIPPLE_LIFE) return 0
  const off = (distance - age * RIPPLE_SPEED * r.strength) / (RING_PX * r.strength)
  const fade = 1 - age / RIPPLE_LIFE
  return r.strength * Math.exp(-off * off) * fade * fade
}

export function clamp01(v: number): number {
  return v < 0 ? 0 : v > 1 ? 1 : v
}

/** A small seeded generator, so a still frame and a resize lay out the same way. */
export function seeded(seed: number): () => number {
  let s = seed >>> 0
  return () => {
    s = (s + 0x6d2b79f5) >>> 0
    let v = Math.imul(s ^ (s >>> 15), 1 | s)
    v ^= v + Math.imul(v ^ (v >>> 7), 61 | v)
    return ((v ^ (v >>> 14)) >>> 0) / 4294967296
  }
}
