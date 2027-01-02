/**
 * View state kept in the URL (the hash router's query), so a reload or a link lands in the same place.
 *
 * - `useUrlPatch` / `useUrlParam`: one view's tabs, filters and open panels.
 * - `useUiUrlSync`: mirrors the shared UiProvider state (`q`, `project`, `agent`) both ways. UiProvider sits outside the
 *   router, so this is called from a component inside it (the StatusStrip).
 */
import { useCallback, useEffect, useRef } from 'react'
import { useLocation, useNavigate, useNavigationType, useSearchParams, type Location } from 'react-router'
import type { AgentSource } from '../api/types'
import { useUi, type AgentRef } from '../state/ui'

export type UrlPatch = Record<string, string | null>

/** Marks our own writes, so the sync never reads one of them back as someone following a link. */
const OWN_WRITE = { urlWrite: true } as const

/**
 * The query already asked for, per location. The router applies a navigation in a transition, so several writes can
 * happen before the location changes; each must build on the one before it.
 */
const pending = new WeakMap<Location, string>()

/** Sets (or, with null, removes) query params and leaves the others alone. Replaces the history entry by default. */
export function useUrlPatch() {
  const location = useLocation()
  const navigate = useNavigate()
  return useCallback(
    (patch: UrlPatch, { replace = true }: { replace?: boolean } = {}) => {
      const base = new URLSearchParams(pending.get(location) ?? location.search)
      const next = new URLSearchParams(base)
      for (const [key, value] of Object.entries(patch)) {
        if (value == null) next.delete(key)
        else next.set(key, value)
      }
      const query = next.toString()
      if (query === base.toString()) return
      pending.set(location, query)
      void navigate({ pathname: location.pathname, search: query && `?${query}`, hash: location.hash }, { replace, state: OWN_WRITE })
    },
    [location, navigate],
  )
}

/** One enumerated param. A missing or unknown value reads as `fallback`, and `fallback` is left out of the URL. */
export function useUrlParam<T extends string>(key: string, fallback: T, allowed: readonly T[]): [T, (value: T) => void] {
  const [params] = useSearchParams()
  const patch = useUrlPatch()
  const value = allowed.find((a) => a === params.get(key)) ?? fallback
  const set = useCallback((next: T) => patch({ [key]: next === fallback ? null : next }), [patch, key, fallback])
  return [value, set]
}

const AGENT_SOURCES: readonly AgentSource[] = ['herdr', 'hermes', 'claude_code', 'codex', 'antigravity']

export function agentParam(ref: AgentRef): string {
  return `${ref.source}:${ref.id}`
}

export function parseAgentParam(value: string | null): AgentRef | null {
  if (!value) return null
  const at = value.indexOf(':')
  const source = AGENT_SOURCES.find((s) => s === value.slice(0, at))
  const id = value.slice(at + 1)
  return at > 0 && source && id ? { source, id } : null
}

/**
 * Where an address from before the Projects, Work and Team pages leads now, with its whole query; null for any other address.
 * The one exception is `view=agents`, which `pane=tools` replaces.
 */
export function movedTo(pathname: string, search: string): string | null {
  const params = new URLSearchParams(search)
  const to = (path: string, pane?: string) => {
    const next = new URLSearchParams(pane ? { pane } : {})
    for (const [key, value] of params) if (!(pane && key === 'pane')) next.append(key, value)
    const query = next.toString()
    return query ? `${path}?${query}` : path
  }
  // The router ignores case, so this must too.
  switch (pathname.replace(/\/+$/, '').toLowerCase()) {
    case '/map':
      return to('/projects', 'map')
    case '/lanes':
      return to('/projects', 'lanes')
    case '/board':
      return to('/work', 'board')
    case '/office':
      return to('/team', 'office')
    case '/agents':
      return to('/team', 'sessions')
    case '/activity':
      if (params.get('view') !== 'agents') return to('/chat/steps')
      params.delete('view')
      return to('/team', 'tools')
    default:
      return null
  }
}

/**
 * The section shown inside a page (`pane=`; the first one when it names none). Changing it drops the other section's
 * params and keeps only the search.
 */
export function usePane<T extends string>(panes: readonly [T, ...T[]]): [T, (next: T) => void] {
  const location = useLocation()
  const navigate = useNavigate()
  const params = new URLSearchParams(location.search)
  const pane = panes.find((p) => p === params.get('pane')) ?? panes[0]
  const set = (next: T) => {
    if (next === pane) return
    const q = params.get('q')
    void navigate({ pathname: location.pathname, search: `?${new URLSearchParams(q ? { pane: next, q } : { pane: next })}` })
  }
  return [pane, set]
}

type SyncKey = 'q' | 'project' | 'agent'
type SyncValues = Record<SyncKey, string | null>
const SYNC_KEYS: readonly SyncKey[] = ['q', 'project', 'agent']

/**
 * A link, reload or Back sets the state from the URL; a state change writes the URL. Moving to another view without the
 * params (the rail, a hotkey) keeps the state, as before, and writes it into the new URL.
 */
export function useUiUrlSync(): void {
  const { search, setSearch, selectedProject, selectProject, selectedAgent, selectAgent } = useUi()
  const location = useLocation()
  const navigationType = useNavigationType()
  const patch = useUrlPatch()
  const previous = useRef<{ path: string; url: SyncValues; state: SyncValues } | null>(null)

  useEffect(() => {
    const path = location.pathname
    // An old address is about to be redirected: writing to it now would send him back to it.
    if (movedTo(path, location.search)) return
    const params = new URLSearchParams(location.search)
    // The drawer lives on Projects' list and map, the agent panel on Team's sessions.
    const shown: Record<SyncKey, boolean> = { q: true, project: path === '/projects' && params.get('pane') !== 'lanes', agent: path === '/team' && params.get('pane') === 'sessions' }
    const url: SyncValues = { q: params.get('q') || null, project: params.get('project') || null, agent: params.get('agent') || null }
    const state: SyncValues = { q: search || null, project: selectedProject, agent: selectedAgent ? agentParam(selectedAgent) : null }
    const apply: Record<SyncKey, (v: string | null) => void> = {
      q: (v) => setSearch(v ?? ''),
      project: selectProject,
      agent: (v) => selectAgent(parseAgentParam(v)),
    }
    const before = previous.current
    previous.current = { path, url, state }
    const samePath = before?.path === path
    // The mark stays on the history entry, so Back or Forward onto it is him, not us.
    const own = samePath && navigationType !== 'POP' && (location.state as { urlWrite?: boolean } | null)?.urlWrite === true

    const out: UrlPatch = {}
    for (const key of SYNC_KEYS) {
      if (!shown[key] || url[key] === state[key]) continue
      const urlChanged = !samePath || url[key] !== before.url[key]
      const back = samePath && navigationType === 'POP'
      if (urlChanged && !own && (url[key] !== null || back)) apply[key](url[key])
      else if ((before && state[key] !== before.state[key]) || url[key] === null) out[key] = state[key]
    }
    if (Object.keys(out).length) patch(out)
  }, [location, navigationType, patch, search, setSearch, selectedProject, selectProject, selectedAgent, selectAgent])
}
