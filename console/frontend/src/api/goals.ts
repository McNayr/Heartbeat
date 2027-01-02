/**
 * GET /api/goals: the operator's private goals (goal names and project names only). Kept in memory only: never put
 * what it returns into storage, a message or a log.
 */
import { useQuery } from '@tanstack/react-query'
import { ApiError, apiBase, fetchRead, fixtureResponse, usingFixtures } from './client'
import { TODAY_POLL_MS } from './queries'

export interface Goal {
  name: string
  projects: string[]
}

export interface Goals {
  /** 'unread' also stands for any answer that does not say, so a broken one never reads as "no goals yet". */
  state: 'none' | 'ok' | 'unread'
  /** Where the file is; null when the panel is switched off. */
  file: string | null
  goals: Goal[]
  error: string | null
}

type Raw = Record<string, unknown>
const obj = (v: unknown): Raw => (v && typeof v === 'object' && !Array.isArray(v) ? (v as Raw) : {})
const str = (v: unknown): string => (typeof v === 'string' ? v : '')

export function normalizeGoals(raw: unknown): Goals {
  const r = obj(raw)
  const goals = (Array.isArray(r.goals) ? r.goals.map(obj) : [])
    .map((g) => ({ name: str(g.name), projects: Array.isArray(g.projects) ? g.projects.map(str).filter(Boolean) : [] }))
    .filter((g) => g.name)
  const state = r.state === 'none' ? 'none' : r.state === 'ok' && goals.length ? 'ok' : 'unread'
  return { state, file: str(r.file) || null, goals, error: str(r.error) || null }
}

async function readGoals(): Promise<Goals> {
  const path = '/api/goals'
  if (usingFixtures()) {
    const { status, body } = fixtureResponse('GET', path)
    if (status >= 400) throw new ApiError(status, path, body)
    return normalizeGoals(body)
  }
  const res = await fetchRead(`${apiBase()}${path}`, { headers: { accept: 'application/json' } })
  const body: unknown = await res.json().catch(() => null)
  if (!res.ok) throw new ApiError(res.status, path, body)
  return normalizeGoals(body)
}

export function useGoals() {
  return useQuery({ queryKey: ['goals'], queryFn: readGoals, refetchInterval: TODAY_POLL_MS, retry: 1 })
}
