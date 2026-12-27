/**
 * When his turn starts and ends, from the microphone's level (design part 3: "a pause ends his turn"), and when he
 * talks over her. Pure: the session feeds it a level reading every ~50 ms with the time.
 *
 * - Listening: talking (a level over the bar) for `startMs` starts his turn; `pauseMs` of quiet after that ends it,
 *   and so does `maxTurnMs`. Short clicks fade out instead of adding up.
 * - The bar rises with the room: it is at least `speechLevel`, and three times the room's noise (the quietest
 *   reading of the last `floorWindowMs` before he started, at most `maxFloor`, so a voice from the first moment
 *   still counts).
 * - While she talks: echo cancellation removes most of her voice from the mic, and the bar is higher still
 *   (`bargeLevel`, or six times the room's noise, for `bargeMs`), so her own voice from the speakers does not cut
 *   her off, but his does.
 */

export type TurnEvent = 'speech' | 'end' | 'barge'

export interface TurnOptions {
  speechLevel: number
  bargeLevel: number
  startMs: number
  bargeMs: number
  pauseMs: number
  maxTurnMs: number
  floorWindowMs: number
  /** The loudest the room's noise is taken to be: a voice from the first moment is not mistaken for the room. */
  maxFloor: number
}

export const TURN_DEFAULTS: TurnOptions = {
  speechLevel: 0.02,
  bargeLevel: 0.08,
  startMs: 200,
  bargeMs: 300,
  pauseMs: 1200,
  maxTurnMs: 60_000,
  floorWindowMs: 2000,
  maxFloor: 0.03,
}

/** A gap longer than this between readings (a busy tab) counts as this much. */
const MAX_STEP_MS = 250

export class TurnTaking {
  readonly options: TurnOptions
  private mode: 'listening' | 'speaking' = 'listening'
  private last = 0
  private voiced = 0
  private silent = 0
  private startedAt: number | null = null
  private done = false
  private readings: Array<{ at: number; level: number }> = []
  private floor: number | null = null

  constructor(options: Partial<TurnOptions> = {}) {
    this.options = { ...TURN_DEFAULTS, ...options }
  }

  /** Whether he has started talking in this turn. */
  get started(): boolean {
    return this.startedAt !== null
  }

  /** A fresh turn: listening for him, or (`speaking`) watching for him to talk over her. */
  reset(mode: 'listening' | 'speaking', now: number): void {
    this.mode = mode
    this.last = now
    this.voiced = 0
    this.silent = 0
    this.startedAt = null
    this.done = false
    // the room's noise carries over (her turn in between is not room noise), so he can start talking at once
    this.readings = this.floor === null ? [] : [{ at: now, level: this.floor }]
  }

  /** He is already talking (he talked over her): listen, with his turn started. */
  heard(now: number): void {
    this.reset('listening', now)
    this.startedAt = now
  }

  push(level: number, now: number): TurnEvent | null {
    const o = this.options
    const step = Math.min(Math.max(now - this.last, 0), MAX_STEP_MS)
    this.last = now
    if (this.done) return null
    if (this.mode === 'listening' && this.startedAt === null) this.track(level, now)
    const floor = Math.min(this.floor ?? level, o.maxFloor)

    if (this.mode === 'speaking') {
      this.voiced = level >= Math.max(o.bargeLevel, floor * 6) ? this.voiced + step : Math.max(0, this.voiced - step)
      if (this.voiced < o.bargeMs) return null
      this.done = true
      return 'barge'
    }

    const loud = level >= Math.max(o.speechLevel, floor * 3)
    if (this.startedAt === null) {
      this.voiced = loud ? this.voiced + step : Math.max(0, this.voiced - step)
      if (this.voiced < o.startMs) return null
      this.startedAt = now
      this.silent = 0
      return 'speech'
    }
    this.silent = loud ? 0 : this.silent + step
    if (this.silent < o.pauseMs && now - this.startedAt < o.maxTurnMs) return null
    this.done = true
    return 'end'
  }

  /** The room's noise: the quietest reading of the last few seconds. */
  private track(level: number, now: number): void {
    this.readings.push({ at: now, level })
    const since = now - this.options.floorWindowMs
    while (this.readings.length > 1 && this.readings[0]!.at < since) this.readings.shift()
    this.floor = Math.min(...this.readings.map((r) => r.level))
  }
}
