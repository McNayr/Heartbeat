/**
 * GET /api/today: the home page's one snapshot (what needs the CEO, who is working, what got done, what is next).
 * A missing list reads as empty and a missing value stays null: nothing is filled in that the backend did not say.
 * The exceptions are needs_you and working_now: null or missing means it could not be read, so it stays null.
 * Only [] means nothing. When needs_you is null, needs_you_partial holds what was found and needs_you_unread what failed.
 */

export type NeedKind = 'escalation' | 'question' | 'approval'
export type WorkState = 'working' | 'blocked' | 'idle'
export type Verdict = 'accept' | 'rework' | 'override' | 'none'
export type NextSource = 'directive' | 'plan' | 'tick'

/** Epoch seconds (the contract) or an ISO string. */
export type Stamp = number | string

export interface NeedsYouItem {
  id: string
  kind: NeedKind
  title: string
  why: string
  if_nothing: string
  from: string
  open: string
}

export interface WorkingItem {
  id: string
  who: string
  role: string
  what: string
  project: string
  state: WorkState
  since: Stamp | null
  open: string
}

export interface FinishedItem {
  id: string
  who: string
  what: string
  verdict: Verdict
  reviewed_by: string
  merged: string | null
  open: string
}

export interface NextItem {
  id: string
  what: string
  owner: string
  source: NextSource | null
}

export interface TickerItem {
  at: Stamp | null
  text: string
  open: string
}

export interface TodayHealth {
  usage: { weekly_pct: number | null; resets_at: Stamp | null }
  tick: { last_run: Stamp | null; next_run: Stamp | null; last_summary: string }
  checks: { backend: string; frontend: string }
  services: { console: boolean | null; gateway: boolean | null }
  /** false = no orchestrator on this machine: the chat gateway and the self-check are not set up. */
  orchestrator_set_up?: boolean
}

export interface Today {
  generated_at: Stamp | null
  needs_you: NeedsYouItem[] | null
  needs_you_partial: NeedsYouItem[]
  needs_you_unread: string[]
  working_now: WorkingItem[] | null
  finished_today: FinishedItem[]
  next_up: NextItem[]
  health: TodayHealth
  ticker: TickerItem[]
  /** For each list, the sources it was not read from in full. [] = all were read; null = the backend did not say. */
  lists_unread?: Record<ListName, string[] | null>
}

export type ListName = 'finished_today' | 'next_up' | 'ticker'

type Raw = Record<string, unknown>
const obj = (v: unknown): Raw => (v && typeof v === 'object' && !Array.isArray(v) ? (v as Raw) : {})
const list = (v: unknown): Raw[] => (Array.isArray(v) ? v.map(obj) : [])
const str = (v: unknown): string => (typeof v === 'string' ? v : '')
const flag = (v: unknown): boolean | null => (typeof v === 'boolean' ? v : null)
const stamp = (v: unknown): Stamp | null => ((typeof v === 'number' && v > 0) || (typeof v === 'string' && v) ? v : null)
const oneOf = <T extends string>(v: unknown, allowed: readonly T[]): T | null => allowed.find((a) => a === v) ?? null

/** A kind this page does not know is an escalation: a question would be left out of "needs you". */
const needItems = (v: unknown): NeedsYouItem[] =>
  list(v).map((i) => ({
    id: str(i.id),
    kind: oneOf(i.kind, ['escalation', 'question', 'approval']) ?? 'escalation',
    title: str(i.title),
    why: str(i.why),
    if_nothing: str(i.if_nothing),
    from: str(i.from),
    open: str(i.open),
  }))

const names = (v: unknown): string[] | null => (Array.isArray(v) && v.every((n) => typeof n === 'string' && n) ? (v as string[]) : null)

export function normalizeToday(raw: unknown): Today {
  const r = obj(raw)
  const health = obj(r.health)
  const usage = obj(health.usage)
  const tick = obj(health.tick)
  const checks = obj(health.checks)
  const services = obj(health.services)
  const unread = obj(r.lists_unread)
  return {
    generated_at: stamp(r.generated_at),
    needs_you: Array.isArray(r.needs_you) ? needItems(r.needs_you) : null,
    needs_you_partial: needItems(r.needs_you_partial),
    needs_you_unread: Array.isArray(r.needs_you_unread) ? r.needs_you_unread.map(str) : [],
    working_now: Array.isArray(r.working_now)
      ? list(r.working_now).map((i) => ({
          id: str(i.id),
          who: str(i.who),
          role: str(i.role),
          what: str(i.what),
          project: str(i.project),
          state: oneOf(i.state, ['working', 'blocked', 'idle']) ?? 'idle',
          since: stamp(i.since),
          open: str(i.open),
        }))
      : null,
    finished_today: list(r.finished_today).map((i) => ({
      id: str(i.id),
      who: str(i.who),
      what: str(i.what),
      verdict: oneOf(i.verdict, ['accept', 'rework', 'override', 'none']) ?? 'none',
      reviewed_by: str(i.reviewed_by),
      merged: str(i.merged) || null,
      open: str(i.open),
    })),
    next_up: list(r.next_up).map((i) => ({
      id: str(i.id),
      what: str(i.what),
      owner: str(i.owner),
      source: oneOf(i.source, ['directive', 'plan', 'tick']),
    })),
    health: {
      usage: { weekly_pct: typeof usage.weekly_pct === 'number' ? usage.weekly_pct : null, resets_at: stamp(usage.resets_at) },
      tick: { last_run: stamp(tick.last_run), next_run: stamp(tick.next_run), last_summary: str(tick.last_summary) },
      checks: { backend: str(checks.backend), frontend: str(checks.frontend) },
      services: { console: flag(services.console), gateway: flag(services.gateway) },
      orchestrator_set_up: health.orchestrator_set_up !== false,
    },
    ticker: list(r.ticker).map((i) => ({ at: stamp(i.at), text: str(i.text), open: str(i.open) })),
    lists_unread: { finished_today: names(unread.finished_today), next_up: names(unread.next_up), ticker: names(unread.ticker) },
  }
}
