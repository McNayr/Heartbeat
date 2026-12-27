import { describe, expect, it } from 'vitest'
import { TurnTaking, TURN_DEFAULTS, type TurnEvent } from './turnTaking'

const STEP = 50 // ms between level readings, as the session reads them

/** Feeds `ms` of one level from `at`; returns the events with their times and the time after. */
function feed(turn: TurnTaking, level: number, ms: number, at: number, events: Array<[TurnEvent, number]>): number {
  for (let t = at + STEP; t <= at + ms; t += STEP) {
    const event = turn.push(level, t)
    if (event) events.push([event, t])
  }
  return at + ms
}

const QUIET = 0.003
const VOICE = 0.12

describe('TurnTaking: when his turn starts and ends', () => {
  it('starts his turn once he has talked a moment, and a pause ends it', () => {
    const turn = new TurnTaking()
    const events: Array<[TurnEvent, number]> = []
    turn.reset('listening', 0)
    let t = feed(turn, QUIET, 1000, 0, events)
    t = feed(turn, VOICE, 1500, t, events)
    expect(events).toEqual([['speech', 1000 + TURN_DEFAULTS.startMs]])
    expect(turn.started).toBe(true)
    t = feed(turn, QUIET, TURN_DEFAULTS.pauseMs - STEP, t, events)
    expect(events).toHaveLength(1) // not yet: one reading short of the pause
    feed(turn, QUIET, STEP, t, events)
    expect(events.at(-1)).toEqual(['end', 2500 + TURN_DEFAULTS.pauseMs])
  })

  it('ignores clicks and taps: short sounds never start a turn', () => {
    const turn = new TurnTaking()
    const events: Array<[TurnEvent, number]> = []
    turn.reset('listening', 0)
    let t = 0
    for (let i = 0; i < 10; i++) {
      t = feed(turn, 0.3, 100, t, events)
      t = feed(turn, QUIET, 400, t, events)
    }
    expect(events).toEqual([])
    expect(turn.started).toBe(false)
  })

  it('keeps his turn through a short breath', () => {
    const turn = new TurnTaking()
    const events: Array<[TurnEvent, number]> = []
    turn.reset('listening', 0)
    let t = feed(turn, QUIET, 500, 0, events)
    t = feed(turn, VOICE, 800, t, events)
    t = feed(turn, QUIET, 1000, t, events)
    t = feed(turn, VOICE, 800, t, events)
    expect(events.map(([e]) => e)).toEqual(['speech'])
    feed(turn, QUIET, TURN_DEFAULTS.pauseMs, t, events)
    expect(events.at(-1)).toEqual(['end', 3100 + TURN_DEFAULTS.pauseMs]) // a whole pause after he stopped
  })

  it('ends a very long turn at the time limit', () => {
    const turn = new TurnTaking({ maxTurnMs: 3000 })
    const events: Array<[TurnEvent, number]> = []
    turn.reset('listening', 0)
    const t = feed(turn, QUIET, 500, 0, events)
    feed(turn, VOICE, 5000, t, events)
    expect(events).toEqual([
      ['speech', 700],
      ['end', 3700],
    ])
  })

  it('hears him when he talks from the very first moment', () => {
    const turn = new TurnTaking()
    const events: Array<[TurnEvent, number]> = []
    turn.reset('listening', 0)
    feed(turn, VOICE, 600, 0, events)
    expect(events).toEqual([['speech', TURN_DEFAULTS.startMs]])
  })

  it('raises the bar in a noisy room, so steady noise is not talking', () => {
    const turn = new TurnTaking()
    const events: Array<[TurnEvent, number]> = []
    turn.reset('listening', 0)
    const t = feed(turn, 0.035, 3000, 0, events) // a fan: above the quiet-room bar
    expect(events).toEqual([])
    feed(turn, 0.2, 400, t, events)
    expect(events.map(([e]) => e)).toEqual(['speech'])
  })

  it('hears him at once when he starts talking right after she stops (the quiet of the room carries over)', () => {
    const turn = new TurnTaking()
    const events: Array<[TurnEvent, number]> = []
    turn.reset('listening', 0)
    let t = feed(turn, QUIET, 1000, 0, events)
    turn.reset('speaking', t)
    t = feed(turn, 0.05, 5000, t, events) // her reply, longer than the noise window
    turn.reset('listening', t)
    feed(turn, 0.06, 1000, t, events) // he talks softly straight away, with no quiet moment first
    expect(events).toEqual([['speech', 6000 + TURN_DEFAULTS.startMs]])
  })

  it('counts an already-started turn after he talks over her', () => {
    const turn = new TurnTaking()
    const events: Array<[TurnEvent, number]> = []
    turn.reset('listening', 0)
    let t = feed(turn, QUIET, 500, 0, events)
    turn.reset('speaking', t)
    turn.heard(t)
    expect(turn.started).toBe(true)
    t = feed(turn, VOICE, 500, t, events)
    feed(turn, QUIET, TURN_DEFAULTS.pauseMs, t, events)
    expect(events.map(([e]) => e)).toEqual(['end'])
  })
})

describe('TurnTaking: talking over her', () => {
  it('does not take her own voice from the speakers for his, but stops for him', () => {
    const turn = new TurnTaking()
    const events: Array<[TurnEvent, number]> = []
    turn.reset('listening', 0)
    let t = feed(turn, QUIET, 1000, 0, events)
    turn.reset('speaking', t)
    t = feed(turn, 0.05, 4000, t, events) // her echo: loud enough to start a turn while listening
    expect(events).toEqual([])
    feed(turn, 0.25, 600, t, events)
    expect(events).toEqual([['barge', 5000 + TURN_DEFAULTS.bargeMs]])
  })

  it('needs him to keep talking: a cough is not a barge', () => {
    const turn = new TurnTaking()
    const events: Array<[TurnEvent, number]> = []
    turn.reset('listening', 0)
    let t = feed(turn, QUIET, 500, 0, events)
    turn.reset('speaking', t)
    t = feed(turn, 0.3, 150, t, events)
    feed(turn, QUIET, 1000, t, events)
    expect(events).toEqual([])
  })

  it('does not add up short sounds while she talks', () => {
    const turn = new TurnTaking()
    const events: Array<[TurnEvent, number]> = []
    turn.reset('listening', 0)
    let t = feed(turn, QUIET, 500, 0, events)
    turn.reset('speaking', t)
    for (let i = 0; i < 6; i++) {
      t = feed(turn, 0.3, 150, t, events) // a cough, a cup on the desk
      t = feed(turn, QUIET, 300, t, events)
    }
    expect(events).toEqual([])
  })

  it('uses a higher bar while she talks than while it listens', () => {
    expect(TURN_DEFAULTS.bargeLevel).toBeGreaterThan(TURN_DEFAULTS.speechLevel * 2)
    expect(TURN_DEFAULTS.bargeMs).toBeGreaterThan(TURN_DEFAULTS.startMs)
  })
})
