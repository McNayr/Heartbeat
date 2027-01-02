/**
 * Client for the Console's chat runs and history (docs/API_CONTRACT.md, "Chat runs and history").
 *
 * - `startRun` starts a turn on the Console's run hub (`POST /api/chat/runs`). A backend without the Runs API answers
 *   501 (a backend from before 2026-11-19 answers 404, or 405 through its GET-only page route): that is
 *   `RunsUnsupported`, and the caller sends through `POST /api/chat/stream` instead. 409 is `ChatBusy` (the chat still
 *   works on `runId`); anything else is `ChatRunError` with the backend's reason (status 0: the backend is unreachable).
 * - `streamRun` follows a run's events from `?after=N` (fetch + the SSE reader of chatStream.ts) and resolves with its
 *   `done` event. A stream that ends or breaks before `done` rejects, so the caller re-reads the run and re-attaches.
 * - Answers are normalised: a field a backend leaves out gets its contract default, extra fields pass through.
 */
import { parseExplain } from './approvalExplain'
import { apiBase, fetchRead, fixtureResponse, usingFixtures } from './client'
import { readEvents } from './chatStream'
import type {
  ChatMessage,
  ChatRun,
  ChatRunApproval,
  ChatRunDetail,
  ChatRunDone,
  ChatRunEvent,
  ChatRunStatus,
  ChatSession,
  ChatSessionDetail,
  ChatStep,
  ChatSubject,
  ChatTurn,
} from './types'

export const chatKeys = {
  all: ['chat'] as const,
  runs: (active: boolean) => ['chat', 'runs', { active }] as const,
  sessions: ['chat', 'sessions'] as const,
  session: (id: string) => ['chat', 'session', id] as const,
  run: (id: string) => ['chat', 'run', id] as const,
}

/** A chat call failed. `status` is the HTTP status (0: the backend could not be reached); `message` is the backend's reason. */
export class ChatRunError extends Error {
  status: number
  body: unknown
  constructor(status: number, message: string, body: unknown = null) {
    super(message)
    this.name = 'ChatRunError'
    this.status = status
    this.body = body
  }
}

/** The backend has no Runs API (501, or 404/405 from one that predates it): send through POST /api/chat/stream. */
export class RunsUnsupported extends ChatRunError {
  constructor(status: number, message: string, body: unknown = null) {
    super(status, message, body)
    this.name = 'RunsUnsupported'
  }
}

/** 409 on POST /api/chat/runs: the chat still works on `runId`. */
export class ChatBusy extends ChatRunError {
  runId: string | null
  constructor(message: string, runId: string | null, body: unknown = null) {
    super(409, message, body)
    this.name = 'ChatBusy'
    this.runId = runId
  }
}

const ACTIVE: ReadonlySet<string> = new Set(['starting', 'running', 'waiting_for_approval', 'stopping'])

/** starting | running | waiting_for_approval | stopping */
export function isActiveStatus(status: ChatRunStatus): boolean {
  return ACTIVE.has(status)
}

// ------------------------------------------------------------------ normalisers

type Raw = Record<string, unknown>
const obj = (v: unknown): Raw => (v && typeof v === 'object' && !Array.isArray(v) ? (v as Raw) : {})
const arr = (v: unknown): unknown[] => (Array.isArray(v) ? v : [])
const str = (v: unknown, fallback = ''): string => (typeof v === 'string' ? v : fallback)
const strOrNull = (v: unknown): string | null => (typeof v === 'string' && v ? v : null)
const textOrNull = (v: unknown): string | null => (typeof v === 'string' ? v : null)
const num = (v: unknown, fallback: number): number => (typeof v === 'number' && Number.isFinite(v) ? v : fallback)
const numOrNull = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null)
const describe = (e: unknown): string => (e instanceof Error ? e.message : String(e))

export function normalizeStep(raw: unknown): ChatStep {
  const r = obj(raw)
  return {
    ...r,
    id: str(r.id),
    seq: num(r.seq, -1),
    kind: str(r.kind, 'tool'),
    tool: strOrNull(r.tool),
    label: str(r.label),
    status: str(r.status, 'running'),
    started_at: numOrNull(r.started_at),
    ended_at: numOrNull(r.ended_at),
    duration_s: numOrNull(r.duration_s),
    result: textOrNull(r.result),
  }
}

const APPROVAL_CHOICES = ['once', 'session', 'always', 'deny'] as const

/** The approval shape ApprovalCard takes; `choices` keep the contract's order and drop unknown answers. */
export function normalizeApproval(raw: unknown): ChatRunApproval | null {
  if (!raw || typeof raw !== 'object') return null
  const p = raw as Raw
  const offered = arr(p.choices)
  const explain = parseExplain(p.explain)
  return {
    ...(explain ? { explain } : {}),
    run_id: str(p.run_id),
    command: str(p.command),
    description: str(p.description),
    choices: APPROVAL_CHOICES.filter((c) => offered.includes(c)),
    pattern_key: strOrNull(p.pattern_key),
    request_id: strOrNull(p.request_id),
    execution_generation: numOrNull(p.execution_generation),
    timeout_s: numOrNull(p.timeout_s),
  }
}

export function normalizeRun(raw: unknown): ChatRun {
  const r = obj(raw)
  const status = str(r.status, 'running')
  return {
    ...r,
    run_id: str(r.run_id),
    session_id: str(r.session_id),
    status,
    active: typeof r.active === 'boolean' ? r.active : isActiveStatus(status),
    message: str(r.message),
    started_at: num(r.started_at, Date.now() / 1000),
    ended_at: numOrNull(r.ended_at),
    current: strOrNull(r.current),
    step_count: num(r.step_count, 0),
    error: strOrNull(r.error),
  }
}

export function normalizeRunDetail(raw: unknown): ChatRunDetail {
  const r = obj(raw)
  return {
    ...normalizeRun(r),
    steps: arr(r.steps).map(normalizeStep),
    reply: textOrNull(r.reply),
    approval: normalizeApproval(r.approval),
    last_seq: num(r.last_seq, -1),
  }
}

export function normalizeSession(raw: unknown): ChatSession {
  const r = obj(raw)
  return {
    ...r,
    id: str(r.id),
    title: str(r.title) || 'New chat',
    started_at: numOrNull(r.started_at),
    message_count: num(r.message_count, 0),
    tool_call_count: num(r.tool_call_count, 0),
    active_run_id: strOrNull(r.active_run_id),
  }
}

function normalizeMessages(raw: unknown): ChatMessage[] {
  return arr(raw)
    .map(obj)
    .filter((m) => m.role === 'user' || m.role === 'assistant')
    .map((m) => ({ role: m.role as ChatMessage['role'], text: str(m.text), at: numOrNull(m.at) }))
}

function normalizeTurns(raw: unknown): ChatTurn[] {
  return arr(raw)
    .map(obj)
    .map((t, i) => ({ index: num(t.index, i), user: str(t.user), at: numOrNull(t.at), steps: arr(t.steps).map(normalizeStep) }))
}

/** The chat's `subject` (the project lane it is about, 2026-11-19): null for none, a malformed one, or an older backend. */
export function normalizeSubject(raw: unknown): ChatSubject | null {
  const r = obj(raw)
  const lane = strOrNull(r.lane)
  if (!lane) return null
  return { lane, project: str(r.project) || lane, name: str(r.name) || lane, matched: r.matched === 'message' ? 'message' : 'title' }
}

export function normalizeSessionDetail(raw: unknown): ChatSessionDetail {
  const r = obj(raw)
  return { session: normalizeSession(r.session), messages: normalizeMessages(r.messages), turns: normalizeTurns(r.turns), subject: normalizeSubject(r.subject) }
}

// ------------------------------------------------------------------ requests

async function parseBody(res: Response): Promise<unknown> {
  const text = await res.text()
  if (!text) return null
  try {
    return JSON.parse(text)
  } catch {
    return text
  }
}

function reasonOf(body: unknown, status: number): string {
  const error = obj(body).error
  if (typeof error === 'string' && error) return error
  if (typeof body === 'string' && body.trim()) return body.trim().slice(0, 300)
  return `HTTP ${status}`
}

interface CallOptions {
  body?: unknown
  /** A 404/405 means the route itself is missing (a backend from before the Runs API), not a missing item. */
  missingMeansUnsupported?: boolean
}

/** The answer's body, or the error its status stands for. */
function answer(status: number, parsed: unknown, missingMeansUnsupported: boolean): unknown {
  if (status >= 200 && status < 300) return parsed
  const reason = reasonOf(parsed, status)
  if (status === 501 || (missingMeansUnsupported && (status === 404 || status === 405))) throw new RunsUnsupported(status, reason, parsed)
  throw new ChatRunError(status, reason, parsed)
}

async function call(method: 'GET' | 'POST', path: string, { body, missingMeansUnsupported = false }: CallOptions = {}): Promise<unknown> {
  if (usingFixtures()) {
    const fixture = fixtureResponse(method, path)
    return answer(fixture.status, structuredClone(fixture.body), missingMeansUnsupported)
  }
  let res: Response
  try {
    res = await (method === 'GET' ? fetchRead : fetch)(`${apiBase()}${path}`, {
      method,
      headers: { accept: 'application/json', ...(body !== undefined ? { 'content-type': 'application/json' } : {}) },
      ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
    })
  } catch (e) {
    throw new ChatRunError(0, `Could not reach the Console backend (${describe(e)})`)
  }
  return answer(res.status, await parseBody(res), missingMeansUnsupported)
}

/** POST /api/chat/runs: start a turn in `sessionId`, or in a new chat without one. */
export async function startRun(message: string, sessionId?: string | null): Promise<ChatRun> {
  try {
    const body = await call('POST', '/api/chat/runs', { body: { message, ...(sessionId ? { session_id: sessionId } : {}) }, missingMeansUnsupported: true })
    return normalizeRun(body)
  } catch (e) {
    if (e instanceof ChatRunError && !(e instanceof RunsUnsupported) && e.status === 409) throw new ChatBusy(e.message, strOrNull(obj(e.body).run_id), e.body)
    throw e
  }
}

/** GET /api/chat/runs (`active`: only the active ones), newest first. */
export async function listRuns({ active = false }: { active?: boolean } = {}): Promise<ChatRun[]> {
  const body = await call('GET', `/api/chat/runs${active ? '?active=1' : ''}`, { missingMeansUnsupported: true })
  return arr(obj(body).runs).map(normalizeRun)
}

/** GET /api/chat/runs/{id}: the run with its steps, reply, pending approval and `last_seq`. */
export async function getRun(runId: string): Promise<ChatRunDetail> {
  return normalizeRunDetail(await call('GET', `/api/chat/runs/${encodeURIComponent(runId)}`))
}

/** POST /api/chat/runs/{id}/stop: Hermes stops at its next safe point and the run ends `cancelled`. */
export async function stopRun(runId: string): Promise<{ run_id: string; status: ChatRunStatus }> {
  const r = obj(await call('POST', `/api/chat/runs/${encodeURIComponent(runId)}/stop`))
  return { ...r, run_id: str(r.run_id, runId), status: str(r.status, 'stopping') }
}

/** GET /api/chat/sessions: the orchestrator's `console-` chats, active ones first, then newest. */
export async function listSessions(limit?: number): Promise<ChatSession[]> {
  const body = await call('GET', `/api/chat/sessions${limit ? `?limit=${limit}` : ''}`, { missingMeansUnsupported: true })
  return arr(obj(body).sessions).map(normalizeSession)
}

/** GET /api/chat/sessions/{id}: the chat's messages and its turns with their steps. */
export async function getSession(sessionId: string): Promise<ChatSessionDetail> {
  return normalizeSessionDetail(await call('GET', `/api/chat/sessions/${encodeURIComponent(sessionId)}`))
}

// ------------------------------------------------------------------ the run's event stream

function parseRunEvent(event: string, data: string): ChatRunEvent | null {
  let p: Raw
  try {
    p = obj(JSON.parse(data))
  } catch {
    return null
  }
  const seq = num(p.seq, -1)
  switch (event) {
    case 'step':
      return { ...normalizeStep(p), event: 'step' }
    case 'status':
      return { event: 'status', seq, status: str(p.status, 'running'), note: strOrNull(p.note) }
    case 'approval':
      return { ...normalizeApproval(p)!, event: 'approval', seq }
    case 'done':
      return { event: 'done', seq, run_id: str(p.run_id), session_id: str(p.session_id), status: str(p.status, 'completed'), reply: textOrNull(p.reply), error: strOrNull(p.error), usage: p.usage ?? null }
    default:
      return null
  }
}

export interface StreamRunOptions {
  /** Only the events with a seq above this one (the run detail's `last_seq`); all of them when below 0. */
  after?: number
  signal?: AbortSignal
  onEvent: (e: ChatRunEvent) => void
}

/** GET /api/chat/runs/{id}/events: replays the run's events after `after`, then the live ones, until `done`. */
export async function streamRun(runId: string, { after = -1, signal, onEvent }: StreamRunOptions): Promise<{ event: 'done' } & ChatRunDone> {
  if (usingFixtures()) return fixtureStream(runId, { signal, onEvent })
  const path = `/api/chat/runs/${encodeURIComponent(runId)}/events${after >= 0 ? `?after=${after}` : ''}`
  let res: Response
  try {
    res = await fetch(`${apiBase()}${path}`, { headers: { accept: 'text/event-stream' }, signal })
  } catch (e) {
    if (signal?.aborted) throw e
    throw new ChatRunError(0, `Could not reach the Console backend (${describe(e)})`)
  }
  if (!res.ok || !res.body) {
    const body = await parseBody(res).catch(() => null)
    throw new ChatRunError(res.status, reasonOf(body, res.status), body)
  }
  try {
    for await (const { event, data } of readEvents(res.body)) {
      const e = parseRunEvent(event, data)
      if (!e) continue
      onEvent(e)
      if (e.event === 'done') return e
    }
  } catch (e) {
    if (signal?.aborted) throw e
    throw new ChatRunError(0, `The run's event stream broke off (${describe(e)})`)
  }
  throw new ChatRunError(0, "The run's event stream ended before the run finished")
}

const aborted = () => new DOMException('The operation was aborted.', 'AbortError')

/** Fixture mode has no event stream: a finished run ends at once, an active one keeps working until the caller lets go. */
async function fixtureStream(runId: string, { signal, onEvent }: Pick<StreamRunOptions, 'signal' | 'onEvent'>): Promise<{ event: 'done' } & ChatRunDone> {
  const run = normalizeRunDetail(await call('GET', `/api/chat/runs/${encodeURIComponent(runId)}`))
  if (!isActiveStatus(run.status)) {
    const done = { event: 'done' as const, seq: run.last_seq + 1, run_id: run.run_id, session_id: run.session_id, status: run.status, reply: run.reply, error: run.error, usage: null }
    onEvent(done)
    return done
  }
  return new Promise((_resolve, reject) => {
    if (signal?.aborted) return reject(aborted())
    signal?.addEventListener('abort', () => reject(aborted()))
  })
}
