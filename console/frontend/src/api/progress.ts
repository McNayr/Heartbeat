/**
 * GET /api/progress: what each plan has merged, in review, being built and not started.
 * Nothing is filled in that the backend did not say: a missing count, state or project list stays null.
 */
import { useQuery } from '@tanstack/react-query'
import { ApiError, apiBase, fetchRead, fixtureResponse, usingFixtures } from './client'
import { TODAY_POLL_MS } from './queries'
import type { Stamp } from './today'

const STATES = ['merged', 'in_review', 'building', 'not_started'] as const
export type ItemState = (typeof STATES)[number]
export type CountKey = ItemState | 'not_recorded'
export type ProgressCounts = Record<CountKey, number | null>

export interface ProgressItem {
  item: string
  state: ItemState | null
  open: string | null
}

export interface ProgressPhase {
  id: string
  name: string
  counts: ProgressCounts | null
  items: ProgressItem[]
}

export interface ProgressProject {
  id: string
  title: string
  updated_at: Stamp | null
  error: string | null
  phases: ProgressPhase[]
  latest: { at: Stamp | null; text: string } | null
}

export interface Progress {
  generated_at: Stamp | null
  /** null: the answer held no list, so nothing is known. [] means no plan records progress. */
  projects: ProgressProject[] | null
  errors: string[]
}

type Raw = Record<string, unknown>
const obj = (v: unknown): Raw => (v && typeof v === 'object' && !Array.isArray(v) ? (v as Raw) : {})
const list = (v: unknown): Raw[] => (Array.isArray(v) ? v.map(obj) : [])
const str = (v: unknown): string => (typeof v === 'string' ? v : '')
const count = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null)
const stamp = (v: unknown): Stamp | null => ((typeof v === 'number' && v > 0) || (typeof v === 'string' && v) ? v : null)

function counts(v: unknown): ProgressCounts | null {
  if (!v || typeof v !== 'object') return null
  const c = obj(v)
  return {
    merged: count(c.merged),
    in_review: count(c.in_review),
    building: count(c.building),
    not_started: count(c.not_started),
    not_recorded: count(c.not_recorded),
  }
}

export function normalizeProgress(raw: unknown): Progress {
  const r = obj(raw)
  return {
    generated_at: stamp(r.generated_at),
    projects: Array.isArray(r.projects)
      ? list(r.projects).map((p) => {
          const latest = obj(p.latest)
          return {
            id: str(p.id),
            title: str(p.title) || str(p.project) || str(p.id),
            updated_at: stamp(p.updated_at),
            error: str(p.error) || null,
            phases: list(p.phases).map((ph) => ({
              id: str(ph.id),
              name: str(ph.name) || str(ph.id),
              counts: counts(ph.counts),
              items: list(ph.items).map((i) => ({
                item: str(i.item),
                state: STATES.find((s) => s === i.state) ?? null,
                open: str(i.open) || null,
              })),
            })),
            latest: str(latest.text) ? { at: stamp(latest.at), text: str(latest.text) } : null,
          }
        })
      : null,
    errors: Array.isArray(r.errors) ? r.errors.map((e) => (typeof e === 'string' ? e : JSON.stringify(e))) : [],
  }
}

async function readProgress(): Promise<Progress> {
  const path = '/api/progress'
  if (usingFixtures()) {
    const { status, body } = fixtureResponse('GET', path)
    if (status >= 400) throw new ApiError(status, path, body)
    return normalizeProgress(body)
  }
  const res = await fetchRead(`${apiBase()}${path}`, { headers: { accept: 'application/json' } })
  const body: unknown = await res.json().catch(() => null)
  if (!res.ok) throw new ApiError(res.status, path, body)
  return normalizeProgress(body)
}

/** Polled as often as the rest of Today. */
export function useProgress() {
  return useQuery({ queryKey: ['progress'], queryFn: readProgress, refetchInterval: TODAY_POLL_MS, retry: 1 })
}
