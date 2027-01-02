/** GET /api/replay (backend replay.py): one day of who worked on what. Read-only, loaded once per day. */
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { ApiError, apiBase, fetchRead, usingFixtures } from '../../api/client'

export interface ReplaySegment {
  id: string
  /** ran: start and end on record. running: still going. open: a session's terminal. no_end: no end on record. */
  kind: 'ran' | 'running' | 'open' | 'no_end'
  /** Epoch seconds, cut to the day. */
  from: number
  to: number
  /** Epoch seconds as recorded; `end` is null where no end is on record. */
  start: number
  end: number | null
  /** `end` is when the job was closed: its terminal may have ended earlier. */
  by_close?: boolean
  what: string
  source: 'job' | 'kanban' | 'delegation' | 'chat'
  open: string | null
}

export interface ReplayPerson {
  id: string
  name: string
  title: string | null
  segments: ReplaySegment[]
}

export interface ReplayDay {
  generated_at: number
  day: string
  today: string
  start: number
  end: number
  people: ReplayPerson[]
  /** Staff on the roster with nothing on record this day. */
  no_record: string[]
  /** The sources that were not read in full. */
  unread: string[]
}

/** Fixture mode (the demo) has no records. */
function noRecords(day: string): ReplayDay {
  const now = new Date()
  const start = day ? new Date(`${day}T00:00:00`) : new Date(now.getFullYear(), now.getMonth(), now.getDate())
  const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
  return { generated_at: now.getTime() / 1000, day: iso(start), today: iso(now), start: start.getTime() / 1000, end: start.getTime() / 1000 + 86400, people: [], no_record: [], unread: [] }
}

async function get(day: string): Promise<ReplayDay> {
  if (usingFixtures()) return noRecords(day)
  const path = `/api/replay${day ? `?day=${encodeURIComponent(day)}` : ''}`
  const res = await fetchRead(apiBase() + path, { headers: { accept: 'application/json' } })
  const body: unknown = await res.json().catch(() => null)
  if (!res.ok || !body || !Array.isArray((body as ReplayDay).people)) throw new ApiError(res.status, path, body)
  return body as ReplayDay
}

/** `day` is YYYY-MM-DD, or '' for the server's today. It is read once; only Reload reads it again. */
export const useReplay = (day: string) =>
  useQuery({
    queryKey: ['replay', day],
    queryFn: () => get(day),
    staleTime: Infinity,
    gcTime: 30 * 60_000,
    placeholderData: keepPreviousData,
    retry: 1,
  })
