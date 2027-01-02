/** GET /api/wake-budget (backend wake_budget.py): which lane each alert would have had. Read-only. */
import { useQuery } from '@tanstack/react-query'
import { ApiError, apiBase, fetchRead, usingFixtures } from '../../api/client'

export type Lane = 'now' | 'today' | 'digest' | 'silent'

export interface WakeItem {
  id: string
  source: 'question' | 'approval' | 'message'
  title: string
  detail: string | null
  from: string | null
  /** Epoch seconds; null when the record has no usable time. */
  at: number | null
  open: string | null
  lane: Lane
  /** The rule that chose the lane, in words. */
  why: string
  due: string | null
  /** The day (YYYY-MM-DD) the today lane would have shown it; null while it waits, and in the other lanes. */
  shown_on: string | null
  late: boolean
}

export interface WakeDay {
  day: string
  arrived: number
  now: number
  today: number
  waiting: number
  digest: number
  silent: number
}

export interface WakeBudget {
  generated_at: number
  cap: number
  days: WakeDay[]
  counts: Record<Lane, number>
  held: number
  waiting: number
  late: number
  undated: number
  items: WakeItem[]
  /** What was not read in full, in words. */
  unread: string[]
}

const POLL_MS = 60_000

/** Fixture mode (the demo) has no records, and says so. */
const noRecords = (): WakeBudget => ({
  generated_at: Math.floor(Date.now() / 1000),
  cap: 3,
  days: [],
  counts: { now: 0, today: 0, digest: 0, silent: 0 },
  held: 0,
  waiting: 0,
  late: 0,
  undated: 0,
  items: [],
  unread: ['the records: this is the demo'],
})

async function readWakeBudget(): Promise<WakeBudget> {
  if (usingFixtures()) return noRecords()
  const path = '/api/wake-budget'
  const res = await fetchRead(apiBase() + path, { headers: { accept: 'application/json' } })
  const body: unknown = await res.json().catch(() => null)
  const doc = body as Partial<WakeBudget> | null
  if (!res.ok || !Array.isArray(doc?.items) || !Array.isArray(doc?.days) || !Array.isArray(doc?.unread) || !doc?.counts) {
    throw new ApiError(res.status, path, body)
  }
  return body as WakeBudget
}

export const useWakeBudget = () => useQuery({ queryKey: ['wake-budget'], queryFn: readWakeBudget, refetchInterval: POLL_MS })
