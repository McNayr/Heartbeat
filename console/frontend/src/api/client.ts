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
import { normalizeToday } from './today'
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
  FireRequest,
  Office,
  OfficeRoom,
  PauseRequest,
  Portfolio,
  Project,
  ProjectContext,
  ProjectDetail,
  ReviewRequest,
  Scorecard,
  StaffAction,
  StaffActionResult,
  StaffMember,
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

/** A hung read has failed by now, so the next poll can ask again. The server gives up a stuck shared build after about 60 s. */
const READ_TIMEOUT_MS = 75_000

/**
 * `fetch` for reads only, never for what sends, answers or approves. The limit covers the body too, which is read here.
 * An abort by the caller's own `signal` stays an abort.
 */
export async function fetchRead(url: string, init?: RequestInit): Promise<Response> {
  const limit = AbortSignal.timeout(READ_TIMEOUT_MS)
  const signal = init?.signal ? AbortSignal.any([init.signal, limit]) : limit
  try {
    const res = await fetch(url, { ...init, signal })
    const text = await res.text()
    return new Response(text || null, res)
  } catch (e) {
    if (limit.aborted && !init?.signal?.aborted) throw new Error(`The Console did not answer within ${READ_TIMEOUT_MS / 1000} seconds.`)
    throw e
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const method = init?.method ?? 'GET'
  if (usingFixtures()) {
    const { status, body } = fixtureResponse(method, path)
    if (status >= 400) throw new ApiError(status, path, body)
    return structuredClone(body) as T
  }
  const url = `${apiBase()}${path}`
  const options: RequestInit = {
    ...init,
    headers: { accept: 'application/json', ...(init?.body ? { 'content-type': 'application/json' } : {}), ...init?.headers },
  }
  const res = await (method === 'GET' ? fetchRead(url, options) : fetch(url, options))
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
    errors: r.errors ?? [],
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
      absent: rl.absent ?? [],
      order: rl.order,
    },
    antigravity: normalizeAntigravityUsage(r.antigravity),
    unread: Array.isArray(r.unread) ? r.unread.filter((s) => typeof s === 'string') : [],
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

// ---------------------------------------------------------------- office

const DEFAULT_JUDGE_AFTER = 10

function normalizeScorecard(raw: Partial<Scorecard> | null | undefined, judgeAfter: number): Scorecard {
  const s = raw ?? {}
  const rate = (v: unknown) => (typeof v === 'number' && Number.isFinite(v) ? v : null)
  return {
    jobs_started: num(s.jobs_started),
    jobs_finished: num(s.jobs_finished),
    judge_after: num(s.judge_after) || judgeAfter,
    reviewed: num(s.reviewed),
    accepted_first_pass: num(s.accepted_first_pass),
    first_pass_rate: rate(s.first_pass_rate),
    rework: num(s.rework),
    blocked: num(s.blocked),
    blocked_rate: rate(s.blocked_rate),
    median_cycle_minutes: rate(s.median_cycle_minutes),
    tokens_per_accepted: rate(s.tokens_per_accepted),
    overrides: num(s.overrides),
  }
}

/** GET /api/office with every list and optional field filled in (an unconfigured company answers empty lists). */
export function normalizeOffice(raw: Partial<Office> | null | undefined): Office {
  const r = raw ?? {}
  const judgeAfter = num(r.rules?.judge_after) || DEFAULT_JUDGE_AFTER
  return {
    configured: r.configured ?? false,
    generated_at: r.generated_at ?? '',
    setup_hint: r.setup_hint ?? null,
    can_start: r.can_start ?? !(r.configured ?? false),
    chief_of_staff: r.chief_of_staff ?? null,
    company: r.company ?? null,
    rules: { judge_after: judgeAfter, done_hours: num(r.rules?.done_hours) || 12 },
    rooms: (r.rooms ?? []).map((room: Partial<OfficeRoom>) => ({
      id: room.id ?? '',
      name: room.name ?? room.id ?? '',
      kind: room.kind ?? 'department',
      description: room.description ?? '',
      head: room.head ?? null,
      head_seat: room.head_seat ?? null,
      projects: room.projects ?? [],
      serves_all: room.serves_all ?? false,
    })),
    staff: (r.staff ?? []).map((s: StaffMember) => ({
      ...s,
      reports_to_seat: s.reports_to_seat ?? null,
      reports_to: s.reports_to ?? null,
      manager_label: s.manager_label ?? 'CEO',
      model: s.model ?? null,
      hired_at: s.hired_at ?? null,
      status: s.status ?? 'idle',
      activity: s.activity ?? null,
      job: s.job ?? null,
      approval: s.approval ?? null,
      scorecard: normalizeScorecard(s.scorecard, judgeAfter),
    })),
    vacancies: (r.vacancies ?? []).map((v) => ({ ...v, reports_to_seat: v.reports_to_seat ?? null, candidates: v.candidates ?? [] })),
    alumni: r.alumni ?? [],
    visitors: r.visitors ?? [],
    events: r.events ?? [],
    needs_you: Array.isArray(r.needs_you) ? r.needs_you : null,
    unread: Array.isArray(r.unread) ? r.unread : [],
    record_missing: r.record_missing === true,
  }
}

function isStaffResult(body: unknown): body is StaffActionResult {
  return typeof body === 'object' && body !== null && typeof (body as { ok?: unknown }).ok === 'boolean'
}

/** Plain words for an answer whose body says nothing itself. */
const STATUS_TEXT: Record<number, string> = {
  400: 'The request was not accepted.',
  404: 'Nobody on staff matches that any more.',
  409: 'That has already happened.',
  502: 'The company script failed.',
  504: 'The company script took too long; check the office again in a moment.',
}

/** Every answer of a staff action as its result object; an answer without one becomes a failed result. */
function staffResult(status: number, body: unknown, slug: string | null, action: StaffAction): StaffActionResult {
  const base: StaffActionResult = { ok: false, slug, action, message: '', error: null, reason: null }
  if (isStaffResult(body)) {
    const merged = { ...base, ...body }
    return { ...merged, message: merged.message || merged.error || (merged.ok ? 'Done.' : STATUS_TEXT[status] ?? `The Console answered ${status}.`) }
  }
  const text = typeof body === 'object' && body !== null && typeof (body as { error?: unknown }).error === 'string'
    ? (body as { error: string }).error
    : typeof body === 'string' && body.trim()
      ? body.trim().slice(0, 300)
      : STATUS_TEXT[status] ?? `The Console answered ${status}.`
  return { ...base, message: text, error: text }
}

/**
 * POST a staff action (fire / pause / resume, or a job review). Never throws on an HTTP status: 400 usage, 404
 * unknown, 409 conflict, 502 script error and 504 timeout carry the same result object, which is shown as is.
 * Only an unreachable backend rejects. Fixture mode answers canned results from fixtures/index.ts.
 */
async function postStaffAction(path: string, payload: object, slug: string | null, action: StaffAction): Promise<StaffActionResult> {
  if (usingFixtures()) {
    const { status, body } = fixtureResponse('POST', path)
    return staffResult(status, structuredClone(body), slug, action)
  }
  const res = await fetch(`${apiBase()}${path}`, {
    method: 'POST',
    headers: { accept: 'application/json', 'content-type': 'application/json' },
    body: JSON.stringify(payload),
  })
  return staffResult(res.status, await parseBody(res), slug, action)
}

const staffPath = (slug: string, action: 'fire' | 'pause' | 'resume') => `/api/office/staff/${encodeURIComponent(slug)}/${action}`

export const api = {
  health: () => request<Health>('/api/health'),

  /** The home page's snapshot. */
  today: async () => normalizeToday(await request<unknown>('/api/today')),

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

  /** The company as an office: rooms, staff and what each person is doing (read-only). */
  office: async () => normalizeOffice(await request<Office>('/api/office')),

  /** Fire someone: `{reason (1 to 500 characters), stop_live}`. Their persona is kept, so they can be hired again. */
  fireStaff: (slug: string, req: FireRequest) =>
    postStaffAction(staffPath(slug, 'fire'), { reason: req.reason, stop_live: req.stop_live ?? false }, slug, 'fire'),

  /** Pause someone (they take no new work): `{note?}`. */
  pauseStaff: (slug: string, req: PauseRequest = {}) =>
    postStaffAction(staffPath(slug, 'pause'), req.note?.trim() ? { note: req.note.trim() } : {}, slug, 'pause'),

  resumeStaff: (slug: string) => postStaffAction(staffPath(slug, 'resume'), {}, slug, 'resume'),

  /** The CEO's verdict on a finished job (`accept` or `rework`, with an optional note); it feeds the scorecard. */
  reviewJob: (jobName: string, req: ReviewRequest) =>
    postStaffAction(
      `/api/office/jobs/${encodeURIComponent(jobName)}/review`,
      req.note?.trim() ? { verdict: req.verdict, note: req.note.trim() } : { verdict: req.verdict },
      null,
      'review',
    ),
}

export type Api = typeof api
