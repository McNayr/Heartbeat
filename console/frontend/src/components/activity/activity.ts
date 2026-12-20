/**
 * Activity's data, shaped from the chat's history (GET /api/chat/sessions/{id} `turns`) and the runs this tab follows
 * (ChatProvider): one block per turn, the live run's steps in place of its partial history.
 */
import { isActiveStatus } from '../../api/chatRuns'
import type { ChatRun, ChatSession, ChatStep, ChatTurn } from '../../api/types'
import type { LiveRun, RunSignal } from '../chat/chatState'

/** One block on Activity: what the operator asked, and every step the orchestrator took for it. */
export interface ActivityTurn {
  key: string
  user: string
  /** Epoch seconds; null when unknown. */
  at: number | null
  steps: ChatStep[]
  /** The run this tab follows for this turn: its live steps, status and approval. */
  run: LiveRun | null
  /** The turn has not ended, so a step marked running still runs. */
  live: boolean
}

/** History and the hub stamp the same turn a moment apart. */
const SLACK_S = 2

/**
 * The chat's turns, oldest first. A run this tab follows replaces the past turn it overlaps (the history holds only
 * the steps written so far); a past turn no run covers stays as it is. `working`: the chat runs a turn this tab does
 * not follow yet, so its newest turn is live.
 */
export function buildTurns(history: ChatTurn[], runs: LiveRun[], working: boolean): ActivityTurn[] {
  const covered = new Set<number>()
  const timed: Array<{ at: number; order: number; turn: ActivityTurn }> = []
  let order = 0
  for (const run of runs) {
    const from = run.startedAt / 1000 - SLACK_S
    const to = run.endedAt != null ? run.endedAt / 1000 + SLACK_S : Number.POSITIVE_INFINITY
    const i = history.findIndex((t, j) => !covered.has(j) && t.at != null && t.at >= from && t.at <= to)
    const past = i >= 0 ? history[i]! : null
    if (past) covered.add(i)
    const at = past?.at ?? run.startedAt / 1000
    const steps = run.steps.length || !past ? run.steps : past.steps
    timed.push({ at, order: order++, turn: { key: run.runId, user: past?.user || run.message, at, steps, run, live: isActiveStatus(run.status) } })
  }
  let lastAt = 0
  history.forEach((t, i) => {
    const at = t.at ?? lastAt
    lastAt = at
    if (!covered.has(i)) timed.push({ at, order: order++, turn: { key: `turn-${t.index}-${i}`, user: t.user, at: t.at, steps: t.steps, run: null, live: false } })
  })
  timed.sort((a, b) => a.at - b.at || a.order - b.order)
  const turns = timed.map((t) => t.turn)
  const last = turns.at(-1)
  if (working && last && !turns.some((t) => t.live)) turns[turns.length - 1] = { ...last, live: true }
  return turns
}

export type ActivityPhase = 'idle' | 'working' | 'approval' | 'stopping'

export const PHASE_LABEL: Record<ActivityPhase, string> = {
  idle: 'Idle',
  working: 'Working',
  approval: 'Waiting for your approval',
  stopping: 'Stopping…',
}

/** The chat's state: its followed run's status when it has one, else what the hub's lists say. */
export function phaseOf(run: LiveRun | null, signal: RunSignal | undefined): ActivityPhase {
  if (run && isActiveStatus(run.status)) return run.status === 'waiting_for_approval' ? 'approval' : run.status === 'stopping' ? 'stopping' : 'working'
  if (signal === 'approval') return 'approval'
  return signal === 'working' ? 'working' : 'idle'
}

/** Newest first; chats without a start time (just created) on top. */
export function newestFirst(sessions: ChatSession[]): ChatSession[] {
  return [...sessions].sort((a, b) => (b.started_at ?? Number.MAX_SAFE_INTEGER) - (a.started_at ?? Number.MAX_SAFE_INTEGER))
}

/**
 * The chat Activity opens when the url names none: the one working now (the open chat first, else the newest run),
 * else the chat open on the Chat page, else the newest chat.
 */
export function defaultChat({
  sessions,
  followed,
  listed,
  openId,
}: {
  sessions: ChatSession[]
  followed: LiveRun[]
  listed: ChatRun[]
  openId: string | null
}): string | null {
  const working = [
    ...followed.filter((r) => isActiveStatus(r.status)).map((r) => ({ sessionId: r.sessionId, at: r.startedAt })),
    ...listed.filter((r) => r.active).map((r) => ({ sessionId: r.session_id, at: r.started_at * 1000 })),
  ]
  if (openId && working.some((w) => w.sessionId === openId)) return openId
  const newestRun = working.sort((a, b) => b.at - a.at)[0]
  if (newestRun) return newestRun.sessionId
  if (openId) return openId
  return newestFirst(sessions)[0]?.id ?? null
}
