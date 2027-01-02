/**
 * GET /api/usage/value: tokens by model and by person, and results per token.
 * Nothing is filled in that the backend did not say: a missing number or table stays null and shows as "n/a".
 */
import { useQuery } from '@tanstack/react-query'
import { ApiError, apiBase, fetchRead, fixtureResponse, usingFixtures } from '../../api/client'
import { parseTs, zonedTime } from '../../lib/time'
import { STORE_LABEL, fmtTokens } from '../usage/format'

/** The backend reads four weeks of transcripts at most once in this time. */
const POLL_MS = 300_000

export interface Value {
  /** Build jobs with a known outcome and known tokens: what the figure rests on. */
  jobs: number | null
  results: number | null
  tokens_per_result: number | null
  /** null: too few jobs to rank. */
  rank: number | null
}

export interface ValueRow {
  key: string
  name: string
  tokens: number | null
  tokens_before: number | null
  change_pct: number | null
  /** What this week's tokens rest on: sessions for a model, jobs for a person. */
  behind: number | null
  /** The same for the week before. */
  behind_before: number | null
  value: Value | null
}

/** The build jobs all the value figures rest on, by outcome. */
export interface Counted {
  results: number | null
  sent_back: number | null
  failed: number | null
}

export interface UsageValue {
  generated_at: string | null
  week_days: number
  results_days: number
  min_jobs: number
  /** What could not be read: tokens, jobs, reviews, merges, and the stores hermes, claude_code, codex (`unreadStores`). */
  unread: string[]
  tokens: number | null
  change_pct: number | null
  tokens_without_person: number | null
  by_model: ValueRow[] | null
  by_person: ValueRow[] | null
  counted: Counted | null
  cannot_tell: string[]
}

type Raw = Record<string, unknown>
const obj = (v: unknown): Raw => (v && typeof v === 'object' && !Array.isArray(v) ? (v as Raw) : {})
const str = (v: unknown): string => (typeof v === 'string' ? v : '')
const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null)
const strings = (v: unknown): string[] => (Array.isArray(v) ? v.filter((s): s is string => typeof s === 'string') : [])

function rows(v: unknown, key: 'model' | 'slug', behind: 'sessions' | 'jobs'): ValueRow[] | null {
  if (!Array.isArray(v)) return null
  return v.map(obj).map((r) => {
    const value = obj(r.value)
    return {
      key: str(r[key]),
      name: str(r.name) || str(r[key]) || 'Unnamed',
      tokens: num(r.tokens),
      tokens_before: num(r.tokens_before),
      change_pct: num(r.change_pct),
      behind: num(r[behind]),
      behind_before: num(r[`${behind}_before`]),
      value: r.value ? { jobs: num(value.jobs), results: num(value.results), tokens_per_result: num(value.tokens_per_result), rank: num(value.rank) } : null,
    }
  })
}

export function normalizeValue(raw: unknown): UsageValue {
  const r = obj(raw)
  const outcomes = obj(r.outcomes)
  const counted = obj(outcomes.counted)
  return {
    generated_at: str(r.generated_at) || null,
    week_days: num(r.week_days) ?? 7,
    results_days: num(r.results_days) ?? 28,
    min_jobs: num(r.min_jobs) ?? 10,
    unread: strings(r.unread),
    tokens: num(r.tokens),
    change_pct: num(r.change_pct),
    tokens_without_person: num(r.tokens_without_person),
    by_model: rows(r.by_model, 'model', 'sessions'),
    by_person: rows(r.by_person, 'slug', 'jobs'),
    counted: outcomes.counted ? { results: num(counted.results), sent_back: num(counted.sent_back), failed: num(counted.failed) } : null,
    cannot_tell: strings(r.cannot_tell),
  }
}

async function readValue(): Promise<UsageValue> {
  const path = '/api/usage/value'
  if (usingFixtures()) {
    const { status, body } = fixtureResponse('GET', path)
    if (status >= 400) throw new ApiError(status, path, body)
    return normalizeValue(body)
  }
  const res = await fetchRead(`${apiBase()}${path}`, { headers: { accept: 'application/json' } })
  const body: unknown = await res.json().catch(() => null)
  if (!res.ok) throw new ApiError(res.status, path, body)
  return normalizeValue(body)
}

export function useUsageValue() {
  return useQuery({ queryKey: ['usage-value'], queryFn: readValue, refetchInterval: POLL_MS, staleTime: POLL_MS, retry: 1 })
}

const TOKEN_STORES = ['hermes', 'claude_code', 'codex']

/** The token stores that could not be read in full: every sum of tokens may be short. */
export function unreadStores(data: UsageValue | undefined): string[] {
  return (data?.unread ?? []).filter((what) => TOKEN_STORES.includes(what))
}

/** Whether jobs' tokens may be short: only Claude Code and Codex sessions are matched to jobs. */
export function jobTokensShort(data: UsageValue | undefined): boolean {
  return unreadStores(data).some((store) => store !== 'hermes')
}

/** "Hermes", "Hermes and Codex", "Hermes, Claude Code and Codex". */
export function storeNames(stores: string[]): string {
  const names = stores.map((store) => STORE_LABEL[store] ?? store)
  return names.length > 1 ? `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}` : (names[0] ?? '')
}

/** The rows ranked first. Empty when nothing is ranked, or when the first has no result to show. */
export function best(list: ValueRow[] | null): ValueRow[] {
  return (list ?? []).filter((r) => r.value?.rank === 1 && r.value.tokens_per_result !== null)
}

/** "Up 75%", "Down 20%", "No change"; null when there is nothing to compare with. */
export function changeWords(pct: number | null): string | null {
  if (pct === null) return null
  const whole = Math.round(pct)
  return whole === 0 ? 'No change' : `${whole > 0 ? 'Up' : 'Down'} ${Math.abs(whole).toLocaleString('en-US')}%`
}

/**
 * When the week's tokens were counted: "from Dec 26, 3:42 PM EST to Jan 2, 3:42 PM EST". The week ends at the reading,
 * so that it compares with a week before of the same length. The stat tiles on Usage count calendar days, so both name
 * theirs. The times are in the browser's zone, which may not be the Console's, so they name it.
 */
export function weekWords(data: UsageValue | undefined): string {
  const days = data?.week_days ?? 7
  const end = parseTs(data?.generated_at)
  if (end === null) return `in the last ${days * 24} hours`
  const at = (t: number) => zonedTime(t, { date: true })
  return `from ${at(end - days * 86_400_000)} to ${at(end)}`
}

export const tokens = (n: number | null): string => (n === null ? 'n/a' : fmtTokens(n))

export function plural(n: number | null, one: string): string {
  return n === null ? `n/a ${one}s` : `${n.toLocaleString('en-US')} ${one}${n === 1 ? '' : 's'}`
}
