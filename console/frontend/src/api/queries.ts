/**
 * React Query hooks per endpoint. Polling defaults to 5 s (contract floor);
 * the live-events layer bumps it to 30 s while the SSE stream is healthy and
 * invalidates queries on `agents|board|portfolio` events.
 */
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { api, apiBase, ApiError, fixtureResponse, usingFixtures } from './client'
import type { AgentSource, ChatRequest, CompanyActionResult, ShowInHerdrResult } from './types'
import { useLive } from '../state/live'

export const qk = {
  health: ['health'] as const,
  portfolio: ['portfolio'] as const,
  project: (slug: string) => ['project', slug] as const,
  context: (slug: string) => ['project', slug, 'context'] as const,
  agents: ['agents'] as const,
  agent: (source: AgentSource, id: string) => ['agents', source, id] as const,
  board: ['board'] as const,
  /** GET /api/office. LiveProvider also invalidates it on `agents` and `board` events (it joins both). */
  office: ['office'] as const,
  today: ['today'] as const,
}

export const TODAY_POLL_MS = 10_000

/** The Today page's snapshot, every 10 s (the event stream does not announce it, so it does not slow down). */
export function useToday() {
  return useQuery({ queryKey: qk.today, queryFn: api.today, refetchInterval: TODAY_POLL_MS, retry: 1 })
}

export function useHealth() {
  const { pollInterval } = useLive()
  return useQuery({ queryKey: qk.health, queryFn: api.health, refetchInterval: pollInterval, retry: 1 })
}

export function usePortfolio() {
  const { pollInterval } = useLive()
  return useQuery({ queryKey: qk.portfolio, queryFn: api.portfolio, refetchInterval: pollInterval * 3, retry: 1 })
}

export function useProject(slug: string | null) {
  return useQuery({
    queryKey: qk.project(slug ?? '∅'),
    queryFn: () => api.project(slug!),
    enabled: !!slug,
  })
}

/** Polled while a drawer tab shows it. Not while never read: each poll would swap the error for "Reading…". */
export function useProjectContext(slug: string | null, enabled = true) {
  const { pollInterval } = useLive()
  return useQuery({
    queryKey: qk.context(slug ?? '∅'),
    queryFn: () => api.projectContext(slug!),
    enabled: !!slug && enabled,
    staleTime: 15_000,
    refetchInterval: (query) => (query.state.data === undefined ? false : pollInterval * 3),
  })
}

export function useAgents() {
  const { pollInterval } = useLive()
  return useQuery({ queryKey: qk.agents, queryFn: () => api.agents(), refetchInterval: pollInterval, retry: 1 })
}

export function useAgentDetail(source: AgentSource | null, id: string | null) {
  const { pollInterval } = useLive()
  return useQuery({
    queryKey: qk.agent(source ?? 'hermes', id ?? '∅'),
    queryFn: () => api.agentDetail(source!, id!),
    enabled: !!source && !!id,
    refetchInterval: pollInterval,
  })
}

export function useBoard() {
  const { pollInterval } = useLive()
  return useQuery({ queryKey: qk.board, queryFn: api.board, refetchInterval: pollInterval, retry: 1 })
}

/** The Office view's company snapshot: polls like the agents (5 s, 30 s while the event stream is open). */
export function useOffice() {
  const { pollInterval } = useLive()
  return useQuery({ queryKey: qk.office, queryFn: api.office, refetchInterval: pollInterval, retry: 1 })
}

export function useChat() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (req: ChatRequest) => api.chat(req),
    onSuccess: () => {
      // The orchestrator may have created cards or spawned agents.
      void qc.invalidateQueries({ queryKey: qk.board })
      void qc.invalidateQueries({ queryKey: qk.agents })
    },
  })
}

// ------------------------------------------------------------------ office: Show in Herdr, start and rename

/** Plain words for an Office answer whose body says nothing itself. */
const OFFICE_STATUS_TEXT: Record<number, string> = {
  400: 'That was not accepted.',
  404: 'Herdr does not show that any more.',
  409: 'That has already happened.',
  502: 'Something went wrong behind the scenes.',
  503: 'The Herdr window is not running.',
  504: 'That took too long; look again in a moment.',
}

function officeText(status: number, body: unknown): string {
  const b = typeof body === 'object' && body !== null ? (body as { message?: unknown; error?: unknown }) : null
  if (b && typeof b.message === 'string' && b.message.trim()) return b.message
  if (b && typeof b.error === 'string' && b.error.trim()) return b.error
  if (typeof body === 'string' && body.trim()) return body.trim().slice(0, 300)
  return OFFICE_STATUS_TEXT[status] ?? (status < 400 ? 'Done.' : `The Console answered ${status}.`)
}

/**
 * POST an Office action and return its result object. Never throws on an HTTP status (the body carries the plain
 * message); only an unreachable backend rejects. Fixture mode answers from fixtures/index.ts.
 */
async function postOffice<T extends { ok: boolean; message: string; error: string | null; reason: string | null }>(path: string, payload: object, base: Omit<T, 'ok' | 'message' | 'error' | 'reason'>): Promise<T> {
  let status: number
  let body: unknown
  if (usingFixtures()) {
    ;({ status, body } = fixtureResponse('POST', path))
    body = structuredClone(body)
  } else {
    const res = await fetch(`${apiBase()}${path}`, {
      method: 'POST',
      headers: { accept: 'application/json', 'content-type': 'application/json' },
      body: JSON.stringify(payload),
    })
    status = res.status
    const text = await res.text()
    try {
      body = text ? JSON.parse(text) : null
    } catch {
      body = text
    }
  }
  const fields: Partial<T> = typeof body === 'object' && body !== null ? (body as Partial<T>) : {}
  const ok = typeof fields.ok === 'boolean' ? fields.ok : status < 400
  const message = officeText(status, body)
  return { ...base, error: null, reason: null, ...fields, ok, message } as T
}

/** "Show in Herdr": bring one terminal into view in the Herdr window. Runs only when the CEO clicks. */
export function showInHerdr(terminal: string): Promise<ShowInHerdrResult> {
  return postOffice<ShowInHerdrResult>(`/api/office/show/${encodeURIComponent(terminal)}`, {}, { terminal, action: null })
}

/** Start the company with its name (company.py init --name). */
export function startCompany(name: string): Promise<CompanyActionResult> {
  return postOffice<CompanyActionResult>('/api/office/company', { name }, { action: 'start' })
}

/** Rename the company (company.py rename --name). */
export function renameCompany(name: string): Promise<CompanyActionResult> {
  return postOffice<CompanyActionResult>('/api/office/company/rename', { name }, { action: 'rename' })
}

/** The CEO's "No, start the record" (company.py found), for an Office that says `record_missing`. */
export function startRecord(): Promise<CompanyActionResult> {
  return postOffice<CompanyActionResult>('/api/office/company/record', { recorded_before: false }, { action: 'found' })
}

export function isApiError(e: unknown): e is ApiError {
  return e instanceof ApiError
}
