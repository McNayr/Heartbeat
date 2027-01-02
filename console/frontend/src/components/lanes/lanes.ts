/**
 * Lanes view data: the GET /api/lanes query, how lanes split into the view's sections, and the
 * plain-language labels a row uses. Pure helpers live here so LaneRow.tsx exports components only.
 */
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../../api/client'
import type { HerdrState, Lane, LaneResumeAction, LaneResumeRequest, LaneState, LaneTerminal } from '../../api/types'
import { rawText, sendWords } from '../../lib/noAnswer'
import { herdrTone, type Tone } from '../../lib/status'
import { POLL_INTERVAL_MS } from '../../state/live'

export const qkLanes = ['lanes'] as const

/**
 * GET /api/lanes. Polls at the 5 s contract floor even while the SSE stream is live: no Herdr event
 * invalidates lanes (only agents/board/portfolio), and the backend caches the payload for 5 s anyway.
 */
export function useLanes() {
  return useQuery({ queryKey: qkLanes, queryFn: api.lanes, refetchInterval: POLL_INTERVAL_MS })
}

/** What became of the last Resume / New session on a lane: the script's one-line message. */
export interface LaneOutcome {
  ok: boolean
  text: string
  /** The script's `error` (stderr tail, reason), shown as a tooltip on failures. */
  detail: string | null
  /** The browser's own words when nothing answered, for a copyable Details. */
  raw?: string
}

/**
 * How long a row holds its buttons after it started a Hermes (Create space, Open session, New session) while
 * herdr-app has not detected that Hermes yet. Without the hold the refetched row offers "Open session" under the
 * cursor and a second click starts a second Hermes (2026-11-19); `scripts/lanes.py` guards the same 90 s window.
 */
export const START_HOLD_MS = 15_000

/**
 * Resume / New session for every row: POST /api/lanes/{lane}/resume, then refetch the lanes. Pending requests,
 * outcomes and starts are kept per lane slug here, above the rows, so an outcome stays visible when the refetch
 * moves the lane to another section (a quiet lane that just got its space).
 */
export function useLaneActions() {
  const qc = useQueryClient()
  const [pending, setPending] = useState<Record<string, boolean>>({})
  const [outcomes, setOutcomes] = useState<Record<string, LaneOutcome>>({})
  const [starting, setStarting] = useState<Record<string, boolean>>({})
  const holds = useRef<Record<string, ReturnType<typeof setTimeout>>>({})

  useEffect(() => {
    const timers = holds.current
    return () => Object.values(timers).forEach(clearTimeout)
  }, [])

  const run = useCallback(
    async (lane: string, opts: LaneResumeRequest) => {
      setPending((p) => ({ ...p, [lane]: true }))
      setOutcomes(({ [lane]: _previous, ...rest }) => rest)
      let outcome: LaneOutcome
      let started = false
      try {
        const r = await api.resumeLane(lane, opts)
        outcome = { ok: r.ok, text: r.message || r.error || (r.ok ? 'Done.' : 'Failed.'), detail: r.ok ? null : r.error }
        started = r.ok && !r.dry_run && (r.action === 'created_space' || r.action === 'opened_tab')
      } catch (err) {
        outcome = { ok: false, text: sendWords('the request'), detail: null, raw: rawText(err) }
      }
      setOutcomes((o) => ({ ...o, [lane]: outcome }))
      if (started) {
        clearTimeout(holds.current[lane])
        setStarting((s) => ({ ...s, [lane]: true }))
        holds.current[lane] = setTimeout(() => {
          delete holds.current[lane]
          setStarting(({ [lane]: _over, ...rest }) => rest)
        }, START_HOLD_MS)
      }
      setPending(({ [lane]: _done, ...rest }) => rest)
      void qc.invalidateQueries({ queryKey: qkLanes })
    },
    [qc],
  )

  return { pending, outcomes, starting, run }
}

export interface LaneSections {
  /** Any lane whose terminals are blocked or errored, whatever its kind. */
  needsYou: Lane[]
  /** Main and side lanes that are neither quiet nor superseded. */
  active: Lane[]
  /** Lanes of no Heartbeat project (unattached), not superseded. */
  other: Lane[]
  /** Main lanes with no space, checkpoint, open card or job. */
  quiet: Lane[]
}

/** Splits the lanes into the view's sections, keeping the API order inside each. Superseded lanes are left out. */
export function laneSections(lanes: Lane[]): LaneSections {
  const s: LaneSections = { needsYou: [], active: [], other: [], quiet: [] }
  for (const l of lanes) {
    if (l.state === 'blocked' || l.state === 'error') s.needsYou.push(l)
    else if (l.superseded) continue
    else if (l.quiet) s.quiet.push(l)
    else if (l.kind === 'unattached') s.other.push(l)
    else s.active.push(l)
  }
  return s
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`
}

/** "a", "a or b", "a, b or c" */
export function orList(items: string[]): string {
  if (items.length <= 1) return items.join('')
  return `${items.slice(0, -1).join(', ')} or ${items.at(-1)}`
}

// ------------------------------------------------------------------ row labels

const shellTone: Tone = { label: 'shell', color: 'var(--color-fg-3)', chip: 'text-fg-2 bg-tint/5 border-line-strong' }
const noneTone: Tone = { label: 'none', color: 'var(--color-fg-4)', chip: 'text-fg-3 bg-tint/[0.03] border-line' }

/** The Agents view's state colours (lib/status herdrTone) plus the two lane-only states. */
export function laneTone(state: LaneState | string): Tone {
  if (state in herdrTone) return herdrTone[state as HerdrState]
  return state === 'shell' ? shellTone : noneTone
}

const STATE_TEXT: Record<LaneState, string> = {
  blocked: 'An agent is waiting for you',
  error: 'An agent stopped with an error',
  working: 'An agent is working',
  idle: 'An agent is idle',
  done: 'An agent is done',
  shell: 'Terminals are open, but no agent reports a status',
  none: 'No open terminals',
}

export function laneStateText(state: LaneState | string): string {
  return STATE_TEXT[state as LaneState] ?? state
}

/** Terminal chip: `t1m · hermes · working`, `t1v · shell`. */
export function terminalLabel(t: LaneTerminal): string {
  return [t.address, t.app ?? 'shell', t.state].filter(Boolean).join(' · ')
}

export const RESUME_LABEL: Record<LaneResumeAction, string> = { show: 'Show', open_tab: 'Open session', create_space: 'Create space' }

export function resumeLabel(action: LaneResumeAction | null): string {
  return action ? RESUME_LABEL[action] : 'Resume'
}

/** An agent (any terminal with an `app`) runs in the lane. */
export function hasAgent(lane: Lane): boolean {
  return lane.terminals.some((t) => t.app != null)
}

/**
 * "New session" (`new: true`) is offered when an agent already runs in the lane, so there is something to start
 * next to. Not for a lane without a project home (lanes.py refuses a new session there, exit 4), nor while the
 * preview has no action at all (the Herdr window is down: lanes.py would answer 503).
 */
export function offersNewSession(lane: Lane): boolean {
  return hasAgent(lane) && lane.project != null && lane.home != null && lane.resume.action != null
}

const MATCH_TEXT: Record<string, string> = {
  pinned: 'pinned by the operator',
  exact: 'its name matches exactly',
  prefix: 'its name starts the same',
  tokens: 'its name shares the words',
}

export function spaceTitle(lane: Lane): string {
  const s = lane.space
  if (!s) return 'No Herdr space matches this lane yet'
  const where = s.tab ? `${s.name} / tab ${s.tab.name}` : s.name
  return `Herdr space ${where} · matched: ${s.match}${MATCH_TEXT[s.match] ? ` (${MATCH_TEXT[s.match]})` : ''}`
}

/** "saved just now", "saved 18 min ago", "saved 2 h ago" (under 48 h), "saved 6 days ago". */
export function savedAgo(hours: number | null): string {
  if (hours == null || !Number.isFinite(hours)) return 'saved (time unknown)'
  const minutes = Math.round(hours * 60)
  if (minutes < 1) return 'saved just now'
  if (minutes < 60) return `saved ${minutes} min ago`
  if (hours < 48) return `saved ${Math.round(hours)} h ago`
  return `saved ${Math.round(hours / 24)} days ago`
}
