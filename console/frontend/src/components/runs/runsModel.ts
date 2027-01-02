/** The shapes of GET /api/runs (backend runs.py) and what the All runs tab derives from them. */
import { parseTs } from '../../lib/time'

export type RunSource = 'dispatch' | 'kanban' | 'delegation' | 'chat' | 'herdr'
export type RunState = 'working' | 'blocked' | 'idle' | 'done' | 'error' | 'unknown'

export interface Run {
  id: string
  source: RunSource
  who: string
  what: string
  state: RunState
  since: string | null
  last_activity_at: string | null
  terminal: string | null
  drilldown: { kind: string; target: string }
  /** A name to show; null when there is no usable one, absent on an older backend. Then show "Job for <who>".
   *  Never fall back to `what`: it can be the text the rule rejected. */
  plain_title?: string | null
  /** The project's slug, sent for staff jobs only. */
  project?: string | null
  /** False when `last_activity_at` does not move during work (session jobs, one-shot claude and agy jobs, hc panes).
   *  Absent means it does. */
  activity_tracked?: boolean
}

export interface RunsDocument {
  generated_at: string | null
  runs: Run[]
  sources: { source: string; available: boolean; error: string | null }[]
}

export const SOURCE_LABEL: Record<RunSource, string> = {
  dispatch: 'Staff job',
  kanban: 'Kanban worker',
  delegation: 'Delegation',
  chat: 'Chat run',
  herdr: 'Pane',
}

/** A working run with no recorded activity for this long is warned about. */
export const STALL_MS = 10 * 60_000

/** What `isStalled` cannot see, said on the page so that no warning does not read as all clear. */
export const STALL_COVERAGE =
  'Stall warnings cover only one-shot codex jobs, kanban workers and legacy Herdr panes. Other runs can hang without a warning.'

/**
 * Only a real activity time counts. A delegation's `last_activity_at` is its record's last update, which is not known
 * to move while the helper works, so silence there proves nothing. A running chat turn reports no time at all.
 */
export function isStalled(run: Run, now: number): boolean {
  const last = parseTs(run.last_activity_at)
  if (run.activity_tracked === false) return false
  return run.state === 'working' && run.source !== 'delegation' && last != null && now - last > STALL_MS
}

export const RANGES = ['1h', '6h', '24h', 'all'] as const
export type Range = (typeof RANGES)[number]
const HOURS: Record<Exclude<Range, 'all'>, number> = { '1h': 1, '6h': 6, '24h': 24 }

/** The left edge of the clock every row shares; its right edge is `now`. */
export function windowStart(range: Range, runs: Run[], now: number): number {
  if (range !== 'all') return now - HOURS[range] * 3_600_000
  const starts = runs.map((r) => parseTs(r.since)).filter((t): t is number => t != null && t < now)
  return starts.length ? Math.min(...starts) : now - 3_600_000
}

/** A run's bar in percent of the window, or null when there is nothing honest to draw. */
export function barFor(run: Run, from: number, now: number): { left: number; width: number; clipped: boolean } | null {
  const start = parseTs(run.since)
  if (start == null) return null
  const live = run.state === 'working' || run.state === 'blocked' || run.state === 'idle'
  const end = live ? now : (parseTs(run.last_activity_at) ?? start)
  if (end < from) return null
  const span = now - from
  const left = Math.min(100, Math.max(0, ((start - from) / span) * 100))
  const right = Math.min(100, ((end - from) / span) * 100)
  return { left, width: Math.max(0, right - left), clipped: start < from }
}

export type OpenTarget =
  | { type: 'report'; job: string }
  | { type: 'terminal'; id: string }
  | { type: 'hermes'; session: string }
  | { type: 'chat'; session: string }
  | { type: 'activity'; session: string }
  | { type: 'facts' }

/** Where a row's record is. `facts` is for the runs no Console view can show. */
export function openTarget(run: Run): OpenTarget {
  const { kind, target } = run.drilldown
  // A finished staff tab stays open until it has a verdict; the record of a finished job is its report.
  if (run.source === 'dispatch' && (kind === 'report' || run.state === 'done' || run.state === 'error')) {
    return { type: 'report', job: run.id.slice('dispatch:'.length) }
  }
  if (kind === 'herdr') return { type: 'terminal', id: target }
  if (kind === 'chat') return { type: 'chat', session: target }
  // GET /api/agents/hermes/{id} reads the default profile's sessions only.
  if (kind === 'watch' && target.startsWith('default/')) return { type: 'hermes', session: target.slice('default/'.length) }
  if (kind === 'activity') {
    if (target.startsWith('console-')) return { type: 'activity', session: target }
    if (target && run.id.startsWith('delegation:default:')) return { type: 'hermes', session: target }
  }
  return { type: 'facts' }
}

/** The orchestrator is shown as Master Control, whatever name the roster gives it. */
export function whoName(run: Run, chief: string | null): string {
  const orchestrator =
    run.source === 'chat' ||
    run.id.startsWith('delegation:chat:') ||
    run.id.startsWith('delegation:orchestrator:') ||
    run.who === 'Chief of Staff' ||
    (chief != null && run.who === chief)
  return orchestrator ? 'Master Control' : run.who
}
