/**
 * GET /api/today/overview: the day's work by hour, what went live today and the open questions.
 * A source the backend could not read is null, and stays null: it is never shown as 0.
 */
import { useQuery } from '@tanstack/react-query'
import { ApiError, apiBase, fetchRead, fixtureResponse, usingFixtures } from './client'
import { TODAY_POLL_MS } from './queries'

export interface HourWork {
  /** Epoch seconds at the start of the hour. */
  hour: number
  finished: number
}

export interface NewThing {
  title: string
  at: number | null
  open: string | null
}

export interface Overview {
  generated_at: number | null
  work_by_hour: HourWork[] | null
  finished_total: number | null
  new_today: NewThing[] | null
  questions: { count: number; oldest_at: number | null } | null
}

type Raw = Record<string, unknown>
const obj = (v: unknown): Raw => (v && typeof v === 'object' && !Array.isArray(v) ? (v as Raw) : {})
const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null)

export function normalizeOverview(raw: unknown): Overview {
  const r = obj(raw)
  // one unreadable hour would make the chart understate the day, so the whole series is then unknown
  const hours = Array.isArray(r.work_by_hour) ? r.work_by_hour.map(obj).map((h) => ({ hour: num(h.hour), finished: num(h.finished) })) : null
  const questions = obj(r.questions)
  const count = num(questions.count)
  return {
    generated_at: num(r.generated_at),
    work_by_hour: hours && hours.every((h): h is HourWork => h.hour != null && h.finished != null) ? hours : null,
    finished_total: num(r.finished_total),
    new_today: Array.isArray(r.new_today)
      ? r.new_today.map(obj).map((i) => ({ title: typeof i.title === 'string' ? i.title : '', at: num(i.at), open: typeof i.open === 'string' ? i.open : null }))
      : null,
    questions: count == null ? null : { count, oldest_at: num(questions.oldest_at) },
  }
}

async function readOverview(): Promise<Overview> {
  const path = '/api/today/overview'
  if (usingFixtures()) {
    const { status, body } = fixtureResponse('GET', path)
    if (status >= 400) throw new ApiError(status, path, body)
    return normalizeOverview(body)
  }
  const res = await fetchRead(`${apiBase()}${path}`, { headers: { accept: 'application/json' } })
  const body: unknown = await res.json().catch(() => null)
  if (!res.ok) throw new ApiError(res.status, path, body)
  return normalizeOverview(body)
}

export function useOverview() {
  return useQuery({ queryKey: ['today', 'overview'], queryFn: readOverview, refetchInterval: TODAY_POLL_MS, retry: 1 })
}
