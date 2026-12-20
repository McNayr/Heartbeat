/**
 * POST /api/agents/{terminal}/approval: answer a Hermes approval prompt in an hc terminal
 * (backend/heartbeat_console/approvals.py, which runs scripts/approve.py, the script the
 * orchestrator uses too).
 *
 * Request `{choice, expect?}`. `expect` is the text the operator saw (the row's `activity`): the
 * script answers only while that is still the prompt. Every reply carries the script's result
 * object; the status says what happened:
 *   200 answered · 400 bad choice / terminal id · 409 the prompt cannot take this answer now
 *   (not waiting, choice not offered, no approval panel on screen, prompt changed; nothing was
 *   sent) · 502 hc or the script failed · 504 the key went out but the prompt did not clear in
 *   time, or the script timed out (check the pane).
 *
 * A reply never throws: a refusal is a result to show. Only an unreachable backend rejects.
 */
import { resolveFixture } from '../fixtures'
import { apiBase, usingFixtures } from './client'

export type ApprovalChoice = 'once' | 'session' | 'always' | 'deny'

/** Hermes' order on its approval panel. */
export const APPROVAL_CHOICES: readonly ApprovalChoice[] = ['once', 'session', 'always', 'deny']

export const APPROVAL_LABELS: Record<ApprovalChoice, string> = {
  once: 'Approve once',
  session: 'Approve for this session',
  always: 'Always allow',
  deny: 'Deny',
}

/** scripts/approve.py reasons, plus the route's own `timeout` / `script_error`. */
export type ApprovalReason =
  | 'usage'
  | 'not_waiting'
  | 'not_offered'
  | 'no_panel'
  | 'expect_mismatch'
  | 'hc_error'
  | 'unconfirmed'
  | 'timeout'
  | 'script_error'
  | 'error'

export interface ApprovalResult {
  ok: boolean
  terminal: string | null
  choice: string | null
  /** The digit pressed on the panel; set once a key went out (also on 504). */
  key: string | null
  /** The terminal's status after the answer (working, done, idle…). */
  state_after: string | null
  error: string | null
  reason: ApprovalReason | (string & {}) | null
  /** The choices the panel on screen offers (once it was read). */
  offered: ApprovalChoice[] | null
}

export interface ApprovalRequest {
  choice: ApprovalChoice
  /** The prompt text the operator saw; blank is left out. */
  expect?: string
}

export interface ApprovalOutcome {
  status: number
  result: ApprovalResult
}

function failed(terminal: string, choice: ApprovalChoice, error: string): ApprovalResult {
  return { ok: false, terminal, choice, key: null, state_after: null, error, reason: null, offered: null }
}

function isResult(body: unknown): body is ApprovalResult {
  return typeof body === 'object' && body !== null && typeof (body as { ok?: unknown }).ok === 'boolean'
}

function errorText(body: unknown, status: number): string {
  if (typeof body === 'object' && body !== null && typeof (body as { error?: unknown }).error === 'string') return (body as { error: string }).error
  if (typeof body === 'string' && body.trim()) return body.trim().slice(0, 300)
  return `HTTP ${status}`
}

function outcome(status: number, body: unknown, terminal: string, choice: ApprovalChoice): ApprovalOutcome {
  return { status, result: isResult(body) ? body : failed(terminal, choice, errorText(body, status)) }
}

export async function postAgentApproval(terminal: string, req: ApprovalRequest, init: { signal?: AbortSignal } = {}): Promise<ApprovalOutcome> {
  const path = `/api/agents/${encodeURIComponent(terminal)}/approval`
  const expect = req.expect?.trim()
  const payload = expect ? { choice: req.choice, expect } : { choice: req.choice }
  if (usingFixtures()) {
    const { status, body } = resolveFixture('POST', path)
    return outcome(status, body, terminal, req.choice)
  }
  const res = await fetch(`${apiBase()}${path}`, {
    method: 'POST',
    headers: { accept: 'application/json', 'content-type': 'application/json' },
    body: JSON.stringify(payload),
    signal: init.signal,
  })
  const text = await res.text()
  let body: unknown = text
  try {
    body = text ? JSON.parse(text) : null
  } catch {
    // not JSON: kept as text for the error message
  }
  return outcome(res.status, body, terminal, req.choice)
}
