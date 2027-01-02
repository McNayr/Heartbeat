/** GET /api/handoffs (backend handoffs.py): the chain of each piece of work, newest first. Read-only. */
import { useQuery } from '@tanstack/react-query'
import { ApiError, apiBase, fetchRead, usingFixtures } from '../../api/client'
import type { FeedPerson } from '../feed/api'

export interface HandoffStep {
  kind: 'directive' | 'built' | 'review' | 'sent_back' | 'merged'
  /** A plain statement of the event, or of what is missing. */
  text: string
  /** Epoch seconds; null when the record does not say, as for a job without a recorded end. */
  at: number | null
  /** When a job started; null for every other step. */
  started: number | null
  /** Null when the record does not name who. */
  person: FeedPerson | null
  /** The record's own words. */
  quote: string | null
  open: string | null
  details: string | null
  /** No record holds this link, or it could not be read. */
  missing: boolean
}

export interface HandoffPiece {
  id: string
  title: string | null
  project: string | null
  at: number | null
  steps: HandoffStep[]
}

export interface HandoffsDocument {
  generated_at: number
  pieces: HandoffPiece[]
  /** How many older pieces of work this answer leaves out. */
  older: number
  /** The sources that were not read in full. */
  unread: string[]
}

const PATH = '/api/handoffs'
const POLL_MS = 30_000

/** A Console server from before this route. */
export const notThere = (error: unknown) => error instanceof ApiError && error.status === 404

async function get(): Promise<HandoffsDocument> {
  // fixture mode (the demo) has no records, so it is empty
  if (usingFixtures()) return { generated_at: Math.floor(Date.now() / 1000), pieces: [], older: 0, unread: [] }
  const res = await fetchRead(apiBase() + PATH, { headers: { accept: 'application/json' } })
  const body: unknown = await res.json().catch(() => null)
  if (!res.ok || !body || !Array.isArray((body as HandoffsDocument).pieces)) throw new ApiError(res.status, PATH, body)
  return body as HandoffsDocument
}

export const useHandoffs = () =>
  useQuery({ queryKey: ['handoffs'], queryFn: get, refetchInterval: POLL_MS, retry: (count, error) => count < 1 && !notThere(error) })
