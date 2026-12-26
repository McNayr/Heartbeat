/**
 * React Query hooks per endpoint. Polling defaults to 5 s (contract floor);
 * the live-events layer bumps it to 30 s while the SSE stream is healthy and
 * invalidates queries on `agents|board|portfolio` events.
 */
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { api, ApiError } from './client'
import type { AgentSource, ChatRequest } from './types'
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

export function useProjectContext(slug: string | null, enabled = true) {
  return useQuery({
    queryKey: qk.context(slug ?? '∅'),
    queryFn: () => api.projectContext(slug!),
    enabled: !!slug && enabled,
    staleTime: 15_000,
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

export function isApiError(e: unknown): e is ApiError {
  return e instanceof ApiError
}
