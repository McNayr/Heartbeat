/** GET /api/health/checks (backend/heartbeat_console/checks.py). */
import { useQuery } from '@tanstack/react-query'
import { ApiError, apiBase, usingFixtures } from '../../api/client'

export type CheckStatus = 'pass' | 'fail' | 'unknown' | 'stale' | 'never'

export interface Check {
  id: string
  question: string
  severity: 'critical' | 'high' | 'low'
  every: string | null
  listed: boolean
  status: CheckStatus
  out_of_date: boolean
  checked_at: string | null
  found: string | null
  fix: string | null
  failing_since: string | null
}

export interface ChecksResponse {
  generated_at: string
  available: boolean
  ok: boolean
  errors: { message: string; detail: string }[]
  counts: Record<CheckStatus, number>
  checks: Check[]
}

/** A request that has not answered by now counts as failed, so a hung one cannot leave old results looking current. */
const TIMEOUT_MS = 15_000

/** Fixture mode (the demo) has no checks, and says so. */
const noChecks = (): ChecksResponse => ({
  generated_at: new Date().toISOString(),
  available: false,
  ok: false,
  errors: [],
  counts: { pass: 0, fail: 0, unknown: 0, stale: 0, never: 0 },
  checks: [],
})

async function readChecks(): Promise<ChecksResponse> {
  if (usingFixtures()) return noChecks()
  const path = '/api/health/checks'
  const res = await fetch(`${apiBase()}${path}`, { headers: { accept: 'application/json' }, signal: AbortSignal.timeout(TIMEOUT_MS) })
  const body: unknown = await res.json().catch(() => null)
  const checks = (body as Partial<ChecksResponse> | null)?.checks
  if (!res.ok || !Array.isArray(checks)) throw new ApiError(res.status, path, body)
  return body as ChecksResponse
}

export function useChecks() {
  return useQuery({ queryKey: ['health', 'checks'], queryFn: readChecks, refetchInterval: 30_000 })
}
