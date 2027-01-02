/** GET /api/decisions (backend decisions.py): the ledger's verdicts and decisions, newest first. Read-only. */
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { ApiError, apiBase, fetchRead, usingFixtures } from '../../api/client'

export interface DecisionPerson {
  slug: string
  name: string
}

export interface Decision {
  /** Its line in ledger.jsonl. */
  line: number
  /** Epoch seconds; null when the row has no time. */
  at: number | null
  kind: string
  label: string
  /** Null when the row does not name anybody. */
  who: DecisionPerson | null
  /** Whose work it was about. */
  about: string | null
  /** What a request asked for, and its risk class. */
  want: string | null
  class: string | null
  /** Who a moved-up request went to. */
  to: string | null
  why: string | null
  /** `why` in pieces, when it names a report that can be opened: a piece with a `job` links to that job's report. */
  why_parts?: { text: string; job: string | null }[] | null
  undo: string | null
  job: string | null
  title: string | null
  project: string | null
  /** The job's folder is there, so its report can be opened. */
  report: boolean
  /** The whole ledger row, masked. */
  record: Record<string, unknown>
}

export interface DecisionsDocument {
  generated_at: string
  rows: Decision[]
  /** How many rows match, of `of` in all. */
  total: number
  of: number
  /** The CEO's own rows, which the default list leaves out. */
  own_left_out: number
  people: DecisionPerson[]
  kinds: { kind: string; label: string }[]
  projects: string[]
  /** What was not read in full. */
  unread: string[]
  /** The ledger lines that cannot be read. */
  damaged: number[]
}

export interface DecisionFilters {
  who: string
  kind: string
  project: string
  q: string
  limit: number
}

const PATH = '/api/decisions'
const POLL_MS = 30_000

/** A Console server from before this route. */
export const notThere = (error: unknown) => error instanceof ApiError && error.status === 404

async function get({ limit, ...filters }: DecisionFilters): Promise<DecisionsDocument> {
  // fixture mode (the demo) has no records, so it is empty
  if (usingFixtures())
    return { generated_at: new Date().toISOString(), rows: [], total: 0, of: 0, own_left_out: 0, people: [], kinds: [], projects: [], unread: [], damaged: [] }
  const params = new URLSearchParams(Object.entries(filters).filter(([, value]) => value))
  params.set('limit', String(limit))
  const res = await fetchRead(`${apiBase()}${PATH}?${params.toString()}`, { headers: { accept: 'application/json' } })
  const body: unknown = await res.json().catch(() => null)
  if (!res.ok || !body || !Array.isArray((body as DecisionsDocument).rows)) throw new ApiError(res.status, PATH, body)
  return body as DecisionsDocument
}

export const useDecisions = (filters: DecisionFilters) =>
  useQuery({
    queryKey: ['decisions', filters],
    queryFn: () => get(filters),
    // the list stays up while a filter's answer is on its way
    placeholderData: keepPreviousData,
    refetchInterval: POLL_MS,
    retry: (count, error) => count < 1 && !notThere(error),
  })
