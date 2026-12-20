/**
 * Typed API client for docs/API_CONTRACT.md.
 *
 * - Base URL: `VITE_API_BASE` (empty = same origin; the backend serves
 *   frontend/dist at `/` and the API at `/api`).
 * - Fixture mode: `VITE_USE_FIXTURES=1` resolves every call against
 *   src/fixtures instead of the network (dev + tests).
 * - Every non-2xx response throws `ApiError` with the parsed body.
 */
import { resolveFixture, type FixtureResult } from '../fixtures'
import { resolveChatFixture } from '../fixtures/chat'
import type {
  AgentDetail,
  AgentSource,
  AgentsResponse,
  BoardResponse,
  ChatRequest,
  ChatResponse,
  Health,
  Lane,
  LaneResponse,
  LaneResumeRequest,
  LaneResumeResult,
  LanesResponse,
  Portfolio,
  Project,
  ProjectContext,
  ProjectDetail,
  UsageAntigravity,
  UsageResponse,
  UsageTotals,
} from './types'

export class ApiError extends Error {
  readonly status: number
  readonly body: unknown
  readonly path: string

  constructor(status: number, path: string, body: unknown) {
    const detail =
      body && typeof body === 'object' && 'error' in body && typeof (body as { error: unknown }).error === 'string'
        ? (body as { error: string }).error
        : typeof body === 'string' && body.length
          ? body
          : `HTTP ${status}`
    super(`${detail} (${status} ${path})`)
    this.name = 'ApiError'
    this.status = status
    this.body = body
    this.path = path
  }
}

export function apiBase(): string {
  const base = import.meta.env.VITE_API_BASE
  return typeof base === 'string' ? base.replace(/\/+$/, '') : ''
}

export function usingFixtures(): boolean {
  const v = import.meta.env.VITE_USE_FIXTURES
  return v === '1' || v === 'true'
}

const CHAT_FIXTURE_PATH = /^\/api\/chat\/(runs|sessions)(\/|\?|$)/

/** Fixture mode's routes: the chat runs and history (fixtures/chat.ts), then every other route (fixtures/index.ts). */
export function fixtureResponse(method: string, path: string): FixtureResult {
  return CHAT_FIXTURE_PATH.test(path) ? resolveChatFixture(method, path) : resolveFixture(method, path)
}

async function parseBody(res: Response): Promise<unknown> {
  const text = await res.text()
  if (!text) return null
  try {
    return JSON.parse(text)
  } catch {
    return text
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const method = init?.method ?? 'GET'
  if (usingFixtures()) {
    const { status, body } = fixtureResponse(method, path)
    if (status >= 400) throw new ApiError(status, path, body)
    return structuredClone(body) as T
  }
  const res = await fetch(`${apiBase()}${path}`, {
    ...init,
    headers: { accept: 'application/json', ...(init?.body ? { 'content-type': 'application/json' } : {}), ...init?.headers },
  })
  const body = await parseBody(res)
  if (!res.ok) throw new ApiError(res.status, path, body)
  return body as T
}

// ----------------------------------------------------------- normalisers

export function priorityRank(p: Project): number {
  if (p.status === 'paused') return 1_000_000 + (p.priority ?? 0)
  if (p.priority == null) return 500_000
  return p.priority
}

export function sortProjects(projects: Project[]): Project[] {
  return [...projects].sort((a, b) => priorityRank(a) - priorityRank(b) || a.name.localeCompare(b.name))
}

export function normalizePortfolio(raw: Portfolio): Portfolio {
  return {
    ...raw,
    open_first: raw.open_first ?? [],
    projects: sortProjects(
      (raw.projects ?? []).map((p) => ({
        ...p,
        resume_steps: p.resume_steps ?? [],
        next_moves: p.next_moves ?? [],
        do_not_assume: p.do_not_assume ?? [],
        git: p.git ?? null,
        autonomy_level: p.autonomy_level ?? null,
        last_review: p.last_review ?? null,
      })),
    ),
  }
}

export function normalizeAgents(raw: Partial<AgentsResponse> | null | undefined): AgentsResponse {
  const r = raw ?? {}
  return {
    generated_at: r.generated_at ?? '',
    herdr: { available: false, error: null, agents: [], ...(r.herdr ?? {}) },
    hermes: { available: false, error: null, sessions: [], ...(r.hermes ?? {}) },
    claude_code: { available: false, error: null, sessions: [], ...(r.claude_code ?? {}) },
    codex: { available: false, error: null, sessions: [], ...(r.codex ?? {}) },
    antigravity: { available: false, error: null, sessions: [], ...(r.antigravity ?? {}) },
  }
}

export function normalizeBoard(raw: Partial<BoardResponse> | null | undefined): BoardResponse {
  const r = raw ?? {}
  return {
    generated_at: r.generated_at ?? '',
    available: r.available ?? false,
    error: r.error ?? null,
    boards: r.boards ?? [],
    tasks: (r.tasks ?? []).map((t) => ({
      ...t,
      parents: t.parents ?? [],
      children: t.children ?? [],
      assignee: t.assignee ?? null,
      summary: t.summary ?? null,
      priority: typeof t.priority === 'number' ? t.priority : 0,
    })),
  }
}

// ------------------------------------------------------------------ api

const money = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null)
const num = (v: unknown): number => (typeof v === 'number' && Number.isFinite(v) ? v : 0)

/** agy activity block (sessions/steps per day, no tokens); null when the backend predates agy support. */
function normalizeAntigravityUsage(raw: Partial<UsageAntigravity> | null | undefined): UsageAntigravity | null {
  if (!raw || typeof raw !== 'object') return null
  const t = (raw.totals ?? {}) as Partial<UsageAntigravity['totals']>
  return {
    available: raw.available ?? false,
    error: raw.error ?? null,
    totals: { sessions: num(t.sessions), steps: num(t.steps) },
    by_day: (raw.by_day ?? []).map((d) => ({ date: d.date, sessions: num(d.sessions), steps: num(d.steps) })),
  }
}

export function normalizeUsage(raw: Partial<UsageResponse> | null | undefined): UsageResponse {
  const r = raw ?? {}
  const t = (r.totals ?? {}) as Partial<UsageTotals>
  const tokens_in = num(t.tokens_in)
  const tokens_out = num(t.tokens_out)
  const cache_read = num(t.cache_read)
  const cache_write = num(t.cache_write)
  const rl = r.rate_limits ?? { available: false, anthropic: null, codex: null, raw: null, errors: {} }
  return {
    generated_at: r.generated_at ?? '',
    window_days: num(r.window_days) || 7,
    window_start: r.window_start,
    window_end: r.window_end,
    timezone: r.timezone,
    stores: { hermes: false, claude_code: false, codex: false, ...(r.stores ?? {}) },
    totals: {
      tokens_in,
      tokens_out,
      cache_read,
      cache_write,
      reasoning: num(t.reasoning),
      api_calls: num(t.api_calls),
      sessions: num(t.sessions),
      estimated_cost_usd: money(t.estimated_cost_usd),
      tokens_total: typeof t.tokens_total === 'number' ? t.tokens_total : tokens_in + tokens_out + cache_read + cache_write,
      sessions_without_cost: num(t.sessions_without_cost),
    },
    by_model: (r.by_model ?? []).map((m) => ({
      ...m,
      tokens_total: typeof m.tokens_total === 'number' ? m.tokens_total : num(m.tokens_in) + num(m.tokens_out) + num(m.cache_read) + num(m.cache_write),
      estimated_cost_usd: money(m.estimated_cost_usd),
      share_pct: num(m.share_pct),
    })),
    by_day: (r.by_day ?? []).map((d) => ({ ...d, tokens_total: num(d.tokens_total), estimated_cost_usd: money(d.estimated_cost_usd) })),
    by_source: (r.by_source ?? []).map((s) => ({ ...s, tokens_total: num(s.tokens_total), estimated_cost_usd: money(s.estimated_cost_usd) })),
    by_profile: (r.by_profile ?? []).map((p) => ({ ...p, tokens_total: num(p.tokens_total), estimated_cost_usd: money(p.estimated_cost_usd) })),
    rate_limits: {
      available: rl.available ?? false,
      anthropic: rl.anthropic ? { ...rl.anthropic, windows: rl.anthropic.windows ?? [] } : null,
      codex: rl.codex ? { ...rl.codex, windows: rl.codex.windows ?? [] } : null,
      raw: rl.raw ?? null,
      errors: rl.errors ?? {},
    },
    antigravity: normalizeAntigravityUsage(r.antigravity),
  }
}

// ---------------------------------------------------------------- lanes

export function normalizeLane(raw: Partial<Lane>): Lane {
  const cp = raw.checkpoint
  return {
    lane: raw.lane ?? '',
    project: raw.project ?? null,
    name: raw.name ?? raw.lane ?? '',
    kind: raw.kind ?? 'main',
    priority: typeof raw.priority === 'number' ? raw.priority : null,
    status: raw.status ?? null,
    home: raw.home ?? null,
    superseded: raw.superseded ?? false,
    quiet: raw.quiet ?? false,
    space: raw.space ?? null,
    other_spaces: raw.other_spaces ?? [],
    terminals: raw.terminals ?? [],
    state: raw.state ?? 'none',
    checkpoint: cp ? { ...cp, blockers: cp.blockers ?? [] } : null,
    cards: raw.cards ?? [],
    jobs: raw.jobs ?? [],
    resume: { action: null, terminal: null, hint: '', ...(raw.resume ?? {}) },
  }
}

export function normalizeLanes(raw: Partial<LanesResponse> | null | undefined): LanesResponse {
  const r = raw ?? {}
  return {
    generated_at: r.generated_at ?? '',
    available: { portfolio: false, checkpoints: false, herdr_app: false, board: false, dispatch: false, ...(r.available ?? {}) },
    errors: (r.errors ?? []).map((e) => (typeof e === 'string' ? e : JSON.stringify(e))),
    lanes: (r.lanes ?? []).map(normalizeLane),
    spaces_unmatched: (r.spaces_unmatched ?? []).map((s) => ({ ...s, terminals: s.terminals ?? [], candidates: s.candidates ?? [] })),
  }
}

function isLaneResult(body: unknown): body is LaneResumeResult {
  return typeof body === 'object' && body !== null && typeof (body as { ok?: unknown }).ok === 'boolean'
}

function errorText(body: unknown, status: number): string {
  if (typeof body === 'object' && body !== null && typeof (body as { error?: unknown }).error === 'string') return (body as { error: string }).error
  if (typeof body === 'string' && body.trim()) return body.trim().slice(0, 300)
  return `HTTP ${status}`
}

/** Every answer of POST /api/lanes/{key}/resume as the script's result object; an answer without one becomes a failed result. */
function laneResult(status: number, body: unknown, key: string): LaneResumeResult {
  const base: LaneResumeResult = {
    ok: false,
    lane: key,
    project: null,
    action: null,
    space_id: null,
    tab_id: null,
    terminal: null,
    sent: null,
    message: '',
    dry_run: false,
    argv: null,
    error: null,
    reason: null,
    candidates: [],
  }
  if (isLaneResult(body)) return { ...base, ...body, message: body.message ?? '', candidates: body.candidates ?? [] }
  const text = errorText(body, status)
  return { ...base, message: text, error: text }
}

/**
 * POST /api/lanes/{key}/resume (scripts/lanes.py resume): show the lane's agent in its Herdr space, or start a
 * Hermes session there. Sends `{new, focus}` (defaults false, true). Never throws on an HTTP status: 409 (refused,
 * ambiguous), 503 (Herdr window not running), 502/504 are results to show. Only an unreachable backend rejects.
 */
async function resumeLane(key: string, opts: LaneResumeRequest = {}): Promise<LaneResumeResult> {
  const path = `/api/lanes/${encodeURIComponent(key)}/resume`
  const payload = { new: opts.new ?? false, focus: opts.focus ?? true }
  if (usingFixtures()) {
    const { status, body } = fixtureResponse('POST', path)
    return laneResult(status, structuredClone(body), key)
  }
  const res = await fetch(`${apiBase()}${path}`, {
    method: 'POST',
    headers: { accept: 'application/json', 'content-type': 'application/json' },
    body: JSON.stringify(payload),
  })
  return laneResult(res.status, await parseBody(res), key)
}

export const api = {
  health: () => request<Health>('/api/health'),

  portfolio: async () => normalizePortfolio(await request<Portfolio>('/api/portfolio')),

  project: (slug: string) => request<ProjectDetail>(`/api/projects/${encodeURIComponent(slug)}`),

  projectContext: (slug: string) =>
    request<ProjectContext>(`/api/projects/${encodeURIComponent(slug)}/context`),

  agents: async (limit?: number) =>
    normalizeAgents(await request<AgentsResponse>(`/api/agents${limit ? `?limit=${limit}` : ''}`)),

  agentDetail: async (source: AgentSource, id: string) => {
    const d = await request<AgentDetail>(`/api/agents/${source}/${encodeURIComponent(id)}`)
    return { ...d, transcript_tail: d.transcript_tail ?? [] }
  },

  board: async () => normalizeBoard(await request<BoardResponse>('/api/board')),

  /** Tokens / estimated cost / rate limits over the last `days` local calendar days (1–90, default 7). */
  usage: async (days = 7) => normalizeUsage(await request<UsageResponse>(`/api/usage?days=${days}`)),

  chat: (req: ChatRequest) =>
    request<ChatResponse>('/api/chat', { method: 'POST', body: JSON.stringify(req) }),

  /** Every lane with its Herdr space, terminals, checkpoint, open cards and jobs (backend cache: 5 s). */
  lanes: async () => normalizeLanes(await request<LanesResponse>('/api/lanes')),

  /** One lane by lane slug, project slug or name, or space name (404 not found, 409 ambiguous throw ApiError). */
  lane: async (key: string) => {
    const r = await request<LaneResponse>(`/api/lanes/${encodeURIComponent(key)}`)
    return { ...r, lane: normalizeLane(r.lane) }
  },

  resumeLane,
}

export type Api = typeof api
