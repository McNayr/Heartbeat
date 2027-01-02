/**
 * Client for `POST /api/chat/stream` (docs/API_CONTRACT.md, chat): `fetch` + a ReadableStream SSE
 * reader, because EventSource cannot POST.
 *
 * - `progress`, `delta` and `approval` events reach `onUpdate` as they arrive; `done` resolves with the
 *   same `{reply, session_id}` as `POST /api/chat`; an `error` event rejects with `ChatStreamError`.
 * - Anything that fails before the first event rejects with `ChatStreamUnavailable`. With no
 *   `lostReply` (404 from an older backend, 503, another error status but 502 and 504) the message was
 *   not taken, and the caller falls back to `POST /api/chat`, which keeps owning the 503 "not
 *   configured" handling. With one (no answer, a proxy's 502 or 504, or a stream that broke off or
 *   closed without events) it may have been delivered, and the caller must not send it again.
 * - An `approval` event is the orchestrator waiting on a dangerous-command approval; answer it with
 *   `answerChatApproval` (`POST /api/chat/approval`) while the stream stays open.
 */
import { MASTER_CONTROL } from '../lib/names'
import { parseExplain, type ApprovalExplain } from './approvalExplain'
import { ApiError, apiBase, usingFixtures } from './client'
import type { ChatProgress, ChatRequest, ChatResponse } from './types'

/** How a stream lost its reply: the connection broke off, or it ended cleanly with no `done` or `error`. */
export type LostReply = 'broke-off' | 'ended'

/** The stream never started. */
export class ChatStreamUnavailable extends Error {
  /** Unset: the message was not taken, so `POST /api/chat` may send it. Set: it may have been delivered. */
  readonly lostReply?: LostReply | 'no-answer'

  constructor(message: string, lostReply?: LostReply | 'no-answer') {
    super(message)
    this.name = 'ChatStreamUnavailable'
    this.lostReply = lostReply
  }
}

/** The turn failed on the stream (an `error` event), or the stream started and the reply was lost. */
export class ChatStreamError extends Error {
  /** Set when the reply was lost, so the message may have been acted on; unset for an `error` event. */
  readonly lostReply?: LostReply
  /** An `error` event's `maybe_sent`: the backend's word that the message may have reached the orchestrator. */
  readonly maybeSent: boolean

  constructor(message: string, lostReply?: LostReply, maybeSent = false) {
    super(message)
    this.name = 'ChatStreamError'
    this.lostReply = lostReply
    this.maybeSent = maybeSent
  }
}

/** The answers `POST /api/chat/approval` (and Hermes' `POST /v1/runs/{id}/approval`) takes. */
export type ApprovalChoice = 'once' | 'session' | 'always' | 'deny'
const APPROVAL_CHOICES: readonly ApprovalChoice[] = ['once', 'session', 'always', 'deny']

/** One `approval` event: Hermes holds the turn until it is answered or `approvals.timeout` denies it.
 * `command` / `description` arrive redacted; `choices` are the answers this prompt offers.
 * `request_id` / `execution_generation` name the exact prompt and are echoed back when answering. */
export interface ChatApproval {
  run_id: string
  command: string
  description: string
  choices: ApprovalChoice[]
  pattern_key: string | null
  request_id: string | null
  execution_generation: number | null
  timeout_s: number | null
  /** The approval in plain words; null or missing = unknown. */
  explain?: ApprovalExplain | null
}

/** `POST /api/chat/approval` 200 body. */
export interface ChatApprovalResult {
  run_id: string
  choice: ApprovalChoice
  resolved: boolean
}

export type ChatStreamUpdate =
  | { kind: 'progress'; progress: ChatProgress }
  | { kind: 'delta'; text: string }
  | { kind: 'approval'; approval: ChatApproval }

const str = (v: unknown): string => (typeof v === 'string' ? v : '')
const strOrNull = (v: unknown): string | null => (typeof v === 'string' && v ? v : null)
const numOrNull = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null)
const describe = (e: unknown): string => (e instanceof Error ? e.message : String(e))

function parseData(data: string): Record<string, unknown> {
  try {
    const v: unknown = JSON.parse(data)
    return v && typeof v === 'object' ? (v as Record<string, unknown>) : {}
  } catch {
    return {}
  }
}

function parseApproval(p: Record<string, unknown>): ChatApproval {
  const offered = Array.isArray(p.choices) ? p.choices : []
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

export async function streamChat(
  req: ChatRequest,
  onUpdate: (u: ChatStreamUpdate) => void,
  { signal }: { signal?: AbortSignal } = {},
): Promise<ChatResponse> {
  if (usingFixtures()) throw new ChatStreamUnavailable('fixture mode serves no chat stream')
  let res: Response
  try {
    res = await fetch(`${apiBase()}/api/chat/stream`, {
      method: 'POST',
      headers: { accept: 'text/event-stream', 'content-type': 'application/json' },
      body: JSON.stringify(req),
      signal,
    })
  } catch (e) {
    if (signal?.aborted) throw e
    throw new ChatStreamUnavailable(`POST /api/chat/stream failed: ${describe(e)}`, 'no-answer')
  }
  if (!res.ok || !res.body) {
    // 502 and 504 are a proxy that gave up, not the Console: the Console may still have the message.
    const lost = res.status === 502 || res.status === 504 ? 'no-answer' : undefined
    throw new ChatStreamUnavailable(`POST /api/chat/stream answered HTTP ${res.status}`, lost)
  }

  let started = false
  try {
    for await (const { event, data } of readEvents(res.body)) {
      const payload = parseData(data)
      if (event === 'done') return { reply: str(payload.reply), session_id: str(payload.session_id) }
      if (event === 'error') {
        throw new ChatStreamError(str(payload.error) || `${MASTER_CONTROL} stream failed`, undefined, payload.maybe_sent === true)
      }
      if (event === 'progress') {
        started = true
        onUpdate({ kind: 'progress', progress: { tool: str(payload.tool), preview: str(payload.preview) } })
      } else if (event === 'delta') {
        started = true
        onUpdate({ kind: 'delta', text: str(payload.text) })
      } else if (event === 'approval') {
        started = true
        onUpdate({ kind: 'approval', approval: parseApproval(payload) })
      }
    }
  } catch (e) {
    if (e instanceof ChatStreamError || signal?.aborted) throw e
    if (!started) throw new ChatStreamUnavailable(`POST /api/chat/stream broke off: ${describe(e)}`, 'broke-off')
    throw new ChatStreamError(`The chat stream broke off before the reply arrived (${describe(e)})`, 'broke-off')
  }
  const ended = 'The chat stream ended before the reply arrived'
  if (!started) throw new ChatStreamUnavailable(ended, 'ended')
  throw new ChatStreamError(ended, 'ended')
}

/** `POST /api/chat/approval`: answer an `approval` event with `choice`, echoing its prompt ids. A non-2xx
 * answer rejects with `ApiError` (`body.error` is the reason; 409: no longer pending). */
export async function answerChatApproval(approval: ChatApproval, choice: ApprovalChoice): Promise<ChatApprovalResult> {
  const path = '/api/chat/approval'
  const res = await fetch(`${apiBase()}${path}`, {
    method: 'POST',
    headers: { accept: 'application/json', 'content-type': 'application/json' },
    body: JSON.stringify({
      run_id: approval.run_id,
      choice,
      ...(approval.request_id ? { request_id: approval.request_id } : {}),
      ...(approval.execution_generation != null ? { execution_generation: approval.execution_generation } : {}),
    }),
  })
  const text = await res.text()
  let body: unknown = text
  try {
    body = text ? JSON.parse(text) : null
  } catch {
    // not JSON: keep the text
  }
  if (!res.ok) throw new ApiError(res.status, path, body)
  return body as ChatApprovalResult
}

/** `text/event-stream` frames from a byte stream, per the SSE spec (CRLF / LF / CR line ends,
 * `:` comments such as keep-alive pings, multi-line `data:`); an unterminated last frame is dropped. */
export async function* readEvents(body: ReadableStream<Uint8Array>): AsyncGenerator<{ event: string; data: string }> {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let event = ''
  let data: string[] = []
  try {
    for (;;) {
      const { value, done } = await reader.read()
      buffer += decoder.decode(value, { stream: !done })
      // A trailing CR may be the first half of a CRLF split across chunks: wait for the next chunk.
      const end = !done && buffer.endsWith('\r') ? buffer.length - 1 : buffer.length
      const lines = buffer.slice(0, end).split(/\r\n|\r|\n/)
      buffer = lines.pop()! + buffer.slice(end)
      for (const line of lines) {
        if (line === '') {
          if (data.length) yield { event: event || 'message', data: data.join('\n') }
          event = ''
          data = []
        } else if (!line.startsWith(':')) {
          const colon = line.indexOf(':')
          const field = colon < 0 ? line : line.slice(0, colon)
          const raw = colon < 0 ? '' : line.slice(colon + 1)
          const val = raw.startsWith(' ') ? raw.slice(1) : raw
          if (field === 'event') event = val
          else if (field === 'data') data.push(val)
        }
      }
      if (done) return
    }
  } finally {
    void reader.cancel().catch(() => undefined)
  }
}
