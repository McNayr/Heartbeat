/**
 * Chat state shared by the Chat page, the Activity page and the rail: the open chat, the runs being followed, the
 * fallback turn (POST /api/chat/stream) and what only this tab knows. `ChatProvider` (state/chat.tsx) owns the store
 * and the streams. This file holds the store, its pure transitions and the hooks (no components), so state/chat.tsx
 * exports components only.
 */
import { useQuery } from '@tanstack/react-query'
import { createContext, useContext } from 'react'
import type { ChatApproval, ChatStreamUpdate } from '../../api/chatStream'
import { ChatRunError, chatKeys, getSession, isActiveStatus, listRuns, listSessions, RunsUnsupported } from '../../api/chatRuns'
import type { ChatMessage, ChatProgress, ChatRun, ChatRunApproval, ChatRunDetail, ChatRunEvent, ChatRunStatus, ChatSession, ChatStep } from '../../api/types'
import { MASTER_CONTROL } from '../../lib/names'
import { useLive } from '../../state/live'

/** A run this tab follows (started here, or attached from GET /api/chat/runs?active=1). Times are epoch ms. */
export interface LiveRun {
  runId: string
  sessionId: string
  /** The operator's message: the whole text when sent from this tab or read from the run's detail, else the hub's
   *  short form (at most 200 chars). */
  message: string
  status: ChatRunStatus
  /** In the order they first appeared; a later event replaces a step by id. */
  steps: ChatStep[]
  approval: ChatRunApproval | null
  /** When the pending approval arrived (or was first seen). */
  approvalSince: number | null
  /** The newest event seq applied (-1: none), so a re-attach asks for `?after=lastSeq`. */
  lastSeq: number
  startedAt: number
  endedAt: number | null
  reply: string | null
  error: string | null
}

/** A turn on the fallback path (POST /api/chat/stream): no hub, so progress lines instead of steps. */
export interface StreamTurn {
  /** The chat it was sent from (null: a new chat). */
  sessionId: string | null
  startedAt: number
  progress: Array<ChatProgress & { id: number }>
  approvals: Array<{ id: number; approval: ChatApproval; receivedAt: number }>
  text: string
}

export type ConversationRole = 'user' | 'assistant' | 'error' | 'note'

/** A message only this tab knows: fallback replies, send failures. `at` is epoch ms. */
export interface LocalMessage {
  id: string
  role: ConversationRole
  text: string
  at: number
  /** The browser's own words behind an error, for a copyable Details. */
  detail?: string
}

export interface ChatState {
  /** The open chat (persisted in localStorage `hb.chat.session`); null: a new chat. */
  openId: string | null
  runs: Record<string, LiveRun>
  streamTurn: StreamTurn | null
  /** Messages only this tab knows, for the open chat. */
  local: LocalMessage[]
  /** A message whose POST /api/chat/runs has not answered yet. */
  pending: { sessionId: string | null; text: string; at: number } | null
  /** Whether the backend has the Runs API; null until known. */
  runsSupported: boolean | null
  /** A send answered 503 (orchestrator not configured): when, and which endpoint said so. */
  refused: { at: number; path: string } | null
  /** One plain line under the composer, e.g. "This chat is still working". */
  notice: string | null
}

export function initialChatState(openId: string | null): ChatState {
  return { openId, runs: {}, streamTurn: null, local: [], pending: null, runsSupported: null, refused: null, notice: null }
}

/** A tiny external store: async stream code reads the current state synchronously, React subscribes. */
export class ChatStore {
  private state: ChatState
  private readonly listeners = new Set<() => void>()

  constructor(state: ChatState) {
    this.state = state
  }

  get = (): ChatState => this.state

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener)
    return () => {
      this.listeners.delete(listener)
    }
  }

  update(next: (s: ChatState) => ChatState): void {
    const n = next(this.state)
    if (n === this.state) return
    this.state = n
    for (const listener of this.listeners) listener()
  }

  updateRun(runId: string, next: (r: LiveRun) => LiveRun): void {
    this.update((s) => {
      const r = s.runs[runId]
      if (!r) return s
      const n = next(r)
      return n === r ? s : { ...s, runs: { ...s.runs, [runId]: n } }
    })
  }
}

// ------------------------------------------------------------------ run transitions (pure)

export function runFromSummary(run: ChatRun, message?: string): LiveRun {
  return {
    runId: run.run_id,
    sessionId: run.session_id,
    message: message ?? run.message,
    status: run.status,
    steps: [],
    approval: null,
    approvalSince: null,
    lastSeq: -1,
    startedAt: run.started_at * 1000,
    endedAt: run.ended_at != null ? run.ended_at * 1000 : null,
    reply: null,
    error: run.error,
  }
}

const sameApproval = (a: ChatRunApproval, b: ChatRunApproval) => a.request_id === b.request_id && a.command === b.command

/** Seeds a run from GET /api/chat/runs/{id}: every step so far, the pending approval and `last_seq`. */
export function mergeDetail(r: LiveRun, d: ChatRunDetail, now: number): LiveRun {
  return {
    ...r,
    sessionId: d.session_id || r.sessionId,
    message: r.message.length >= d.message.length ? r.message : d.message,
    status: d.status,
    steps: d.steps,
    approval: d.approval,
    approvalSince: d.approval ? (r.approval && r.approvalSince != null && sameApproval(r.approval, d.approval) ? r.approvalSince : now) : null,
    lastSeq: d.last_seq,
    startedAt: d.started_at * 1000,
    endedAt: d.ended_at != null ? d.ended_at * 1000 : isActiveStatus(d.status) ? null : (r.endedAt ?? now),
    reply: d.reply,
    error: d.error,
  }
}

/** Applies one event of the run's stream; an event at or below `lastSeq` (seen before a re-attach) changes nothing. */
export function applyRunEvent(r: LiveRun, e: ChatRunEvent, now: number): LiveRun {
  if (e.seq >= 0 && e.seq <= r.lastSeq) return r
  const lastSeq = Math.max(r.lastSeq, e.seq)
  switch (e.event) {
    case 'step': {
      const { event: _event, ...step } = e
      const i = r.steps.findIndex((s) => s.id === step.id)
      return { ...r, steps: i < 0 ? [...r.steps, step] : r.steps.map((s, j) => (j === i ? step : s)), lastSeq }
    }
    case 'status': {
      const waiting = e.status === 'waiting_for_approval'
      return { ...r, status: e.status, approval: waiting ? r.approval : null, approvalSince: waiting ? r.approvalSince : null, lastSeq }
    }
    case 'approval': {
      const { event: _event, seq: _seq, ...approval } = e
      return { ...r, status: 'waiting_for_approval', approval, approvalSince: now, lastSeq }
    }
    case 'done':
      return { ...r, status: e.status, reply: e.reply, error: e.error, approval: null, approvalSince: null, endedAt: now, lastSeq }
    default:
      return r
  }
}

/** The hub (or this tab) lost the run: Hermes no longer knows it. */
export function markLost(r: LiveRun, now: number): LiveRun {
  return { ...r, status: 'lost', approval: null, approvalSince: null, endedAt: r.endedAt ?? now, error: r.error ?? `The Console lost track of this turn: ${MASTER_CONTROL} no longer knows it.` }
}

export function withStreamUpdate(turn: StreamTurn | null, u: ChatStreamUpdate, now: number): StreamTurn | null {
  if (!turn) return turn
  if (u.kind === 'delta') return { ...turn, text: turn.text + u.text }
  if (u.kind === 'approval') return { ...turn, approvals: [...turn.approvals, { id: turn.approvals.length, approval: u.approval, receivedAt: now }] }
  return { ...turn, progress: [...turn.progress, { ...u.progress, id: turn.progress.length }] }
}

// ------------------------------------------------------------------ derived

/** Activity, opened on one chat and run (the live bubble's "See all"). */
export function activityHref(sessionId: string, runId?: string | null): string {
  const q = new URLSearchParams({ session: sessionId, ...(runId ? { run: runId } : {}) })
  return `/activity?${q.toString()}`
}

export function runsOf(state: Pick<ChatState, 'runs'>, sessionId: string | null): LiveRun[] {
  if (!sessionId) return []
  return Object.values(state.runs)
    .filter((r) => r.sessionId === sessionId)
    .sort((a, b) => a.startedAt - b.startedAt)
}

/** The chat's newest active run, if any. */
export function activeRunOf(state: ChatState, sessionId: string | null): LiveRun | null {
  return runsOf(state, sessionId).filter((r) => isActiveStatus(r.status)).at(-1) ?? null
}

export function streamTurnOf(state: ChatState, sessionId: string | null): StreamTurn | null {
  return state.streamTurn && state.streamTurn.sessionId === sessionId ? state.streamTurn : null
}

export function pendingOf(state: ChatState, sessionId: string | null): ChatState['pending'] {
  return state.pending && state.pending.sessionId === sessionId ? state.pending : null
}

/** The newest running step (not a note): what the orchestrator is doing now. */
export function currentStep(run: LiveRun): ChatStep | null {
  for (let i = run.steps.length - 1; i >= 0; i--) {
    const s = run.steps[i]!
    if (s.status === 'running' && s.kind !== 'note') return s
  }
  return null
}

export type RunSignal = 'working' | 'approval'

/**
 * Which chats work now, and whether one waits for an approval: the runs this tab follows, plus the server's active
 * runs and the sessions' `active_run_id` (minus runs this tab already saw finish).
 */
export function workingChats(state: Pick<ChatState, 'runs'>, listed: ChatRun[] | undefined, sessions: ChatSession[] | undefined = []): Map<string, RunSignal> {
  const out = new Map<string, RunSignal>()
  const mark = (sessionId: string, status: ChatRunStatus) => {
    if (status === 'waiting_for_approval') out.set(sessionId, 'approval')
    else if (!out.has(sessionId)) out.set(sessionId, 'working')
  }
  const finishedHere = (runId: string) => {
    const r = state.runs[runId]
    return r != null && !isActiveStatus(r.status)
  }
  for (const r of Object.values(state.runs)) if (isActiveStatus(r.status)) mark(r.sessionId, r.status)
  for (const r of listed ?? []) if (r.active && !finishedHere(r.run_id) && !state.runs[r.run_id]) mark(r.session_id, r.status)
  for (const s of sessions) if (s.active_run_id && !finishedHere(s.active_run_id) && !state.runs[s.active_run_id]) mark(s.id, 'running')
  return out
}

// ------------------------------------------------------------------ the conversation

export type ConversationItem =
  | { kind: 'message'; key: string; role: ConversationRole; text: string; at: number | null; detail?: string }
  | { kind: 'run'; key: string; run: LiveRun }
  | { kind: 'stream'; key: string; turn: StreamTurn }

/** History and this tab's runs overlap by at most a few seconds of clock rounding. */
const SLACK_MS = 2_000

function outcome(run: LiveRun): { role: ConversationRole; text: string } | null {
  switch (run.status) {
    case 'completed':
      return null
    case 'cancelled':
      return { role: 'note', text: 'This turn was stopped.' }
    case 'interrupted':
      return { role: 'note', text: 'This turn was interrupted.' }
    case 'failed':
      return { role: 'error', text: run.error || 'This turn failed.' }
    case 'lost':
      return { role: 'error', text: run.error || 'The Console lost track of this turn.' }
    default:
      return { role: 'note', text: `This turn ended (${run.status}).` }
  }
}

const squash = (text: string): string => text.replace(/\s+/g, ' ').trim()

/** Whether a history message carries the run's message. The hub cuts a long one and ends it with "…". */
function carries(inHistory: string, message: string): boolean {
  const [stored, sent] = [squash(inHistory), squash(message)]
  return stored === sent || (sent.endsWith('…') && stored.startsWith(sent.slice(0, -1)))
}

/**
 * The open chat as one list, oldest first: its history (GET /api/chat/sessions/{id}), the messages of this tab's runs
 * that the history does not hold yet (each run matched to its own history message by text and time), how unfinished
 * turns ended, this tab's own messages, then the live bubbles.
 */
export function buildConversation({
  history,
  runs,
  local,
  pending,
  streamTurn,
}: {
  history: ChatMessage[]
  runs: LiveRun[]
  local: LocalMessage[]
  pending: ChatState['pending']
  streamTurn: StreamTurn | null
}): ConversationItem[] {
  const timed: Array<{ at: number; order: number; item: ConversationItem }> = []
  let order = 0
  let lastAt = 0
  history.forEach((m, i) => {
    const at = m.at != null ? m.at * 1000 : lastAt
    lastAt = at
    timed.push({ at, order: order++, item: { kind: 'message', key: `history-${i}`, role: m.role, text: m.text, at: m.at != null ? at : null } })
  })
  /** History messages already matched to a run: one message never stands for two turns. */
  const claimed = new Set<number>()
  /** The first unclaimed history message of the run's turn that matches, from index `from`; -1: none. */
  const claim = (run: LiveRun, role: ChatMessage['role'], from: number, matches: (text: string) => boolean): number => {
    const since = run.startedAt - SLACK_MS
    const until = run.endedAt != null ? run.endedAt + SLACK_MS : Infinity
    const i = history.findIndex((m, j) => j >= from && !claimed.has(j) && m.role === role && m.at != null && m.at * 1000 >= since && m.at * 1000 <= until && matches(m.text))
    if (i >= 0) claimed.add(i)
    return i
  }
  const live: ConversationItem[] = []
  for (const run of runs) {
    const asked = claim(run, 'user', 0, (text) => carries(text, run.message))
    // A run followed after a 409 has no message until its detail arrives: nothing to show yet.
    if (asked < 0 && run.message) timed.push({ at: run.startedAt, order: order++, item: { kind: 'message', key: `${run.runId}-user`, role: 'user', text: run.message, at: run.startedAt } })
    if (isActiveStatus(run.status)) {
      live.push({ kind: 'run', key: run.runId, run })
      continue
    }
    const end = run.endedAt ?? run.startedAt
    const reply = run.reply
    // The reply comes after its own message, when the history holds that one.
    if (reply && claim(run, 'assistant', asked + 1, (text) => squash(text) === squash(reply)) < 0) timed.push({ at: end, order: order++, item: { kind: 'message', key: `${run.runId}-reply`, role: 'assistant', text: reply, at: end } })
    const ended = outcome(run)
    if (ended) timed.push({ at: end, order: order++, item: { kind: 'message', key: `${run.runId}-outcome`, role: ended.role, text: ended.text, at: end } })
  }
  for (const m of local) timed.push({ at: m.at, order: order++, item: { kind: 'message', key: m.id, role: m.role, text: m.text, at: m.at, ...(m.detail ? { detail: m.detail } : {}) } })
  if (pending) timed.push({ at: pending.at, order: order++, item: { kind: 'message', key: 'pending', role: 'user', text: pending.text, at: pending.at } })
  timed.sort((a, b) => a.at - b.at || a.order - b.order)
  const items = timed.map((t) => t.item)
  if (streamTurn) items.push({ kind: 'stream', key: 'stream', turn: streamTurn })
  return [...items, ...live]
}

// ------------------------------------------------------------------ context and hooks

export interface SendResult {
  ok: boolean
  reason?: 'empty' | 'busy' | 'refused' | 'error' | 'gone'
  /** With 'error': the message may have arrived (no answer, or the reply was cut off), so sending it again could send it twice. */
  unsure?: boolean
  /** The run that was started (none on the fallback paths, which have no run ids). */
  runId?: string
}

export interface ChatActions {
  /** Starts a turn in the open chat (a new chat when none is open). */
  send: (text: string) => Promise<SendResult>
  /** Stops the open chat's running turn. */
  stop: () => Promise<void>
  newChat: () => void
  openChat: (id: string) => void
  /**
   * The sidebar's click on a chat: opens it and arms its one auto check (F-AUTO, docs/plans/2026-11-19-chat-auto-check.md).
   * Every other way a chat opens (a reload, Activity's "open in chat", a first turn) and New chat never check (F-QUIET).
   */
  openFromSidebar: (id: string) => void
  /** Forgets a 503 answer (Retry), so the composer comes back. */
  clearRefused: () => void
}

export interface ChatContextValue {
  store: ChatStore
  /** The store's state as the provider last rendered it: consumers read it from here, never subscribe themselves. */
  state: ChatState
  actions: ChatActions
}

export const ChatContext = createContext<ChatContextValue | null>(null)

/** The provider's state, or null outside a ChatProvider (a component that only decorates, like the rail). */
function useOptionalChatState(): ChatState | null {
  return useContext(ChatContext)?.state ?? null
}

/** All chats' signals as one: any waiting for an approval wins, then any working; null when nothing runs. */
export function overallSignal(signals: Map<string, RunSignal>, streaming = false): RunSignal | null {
  const all = [...signals.values()]
  if (all.includes('approval')) return 'approval'
  return all.length || streaming ? 'working' : null
}

/**
 * The rail's dot: whether any chat works now (GET /api/chat/runs?active=1, plus the runs this tab follows and its
 * fallback turn), and whether one waits for an approval.
 */
export function useRunSignal(): RunSignal | null {
  const state = useOptionalChatState()
  const listed = useActiveRuns()
  const runs = state?.runs ?? NO_RUNS
  return overallSignal(workingChats({ runs }, listed.data), state?.streamTurn != null)
}

const NO_RUNS: ChatState['runs'] = {}

export function useChatState(): ChatState & ChatActions {
  const ctx = useContext(ChatContext)
  if (!ctx) throw new Error('useChatState must be used inside <ChatProvider>')
  return { ...ctx.state, ...ctx.actions }
}

const retryUnlessMissing = (failures: number, e: unknown) => !(e instanceof RunsUnsupported) && !(e instanceof ChatRunError && e.status === 404) && failures < 1

/** GET /api/chat/runs?active=1: the turns running now (the rail's dots, the provider's attach list). */
export function useActiveRuns() {
  const { pollInterval } = useLive()
  return useQuery({ queryKey: chatKeys.runs(true), queryFn: () => listRuns({ active: true }), refetchInterval: pollInterval, retry: retryUnlessMissing })
}

/** GET /api/chat/sessions: the sidebar's chats. */
export function useChatSessions() {
  const { pollInterval } = useLive()
  return useQuery({ queryKey: chatKeys.sessions, queryFn: () => listSessions(), refetchInterval: pollInterval * 3, retry: retryUnlessMissing })
}

/** GET /api/chat/sessions/{id}: one chat's messages and turns (not fetched for null). */
export function useChatSession(id: string | null) {
  return useQuery({ queryKey: chatKeys.session(id ?? '∅'), queryFn: () => getSession(id!), enabled: !!id, retry: retryUnlessMissing })
}
