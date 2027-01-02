/**
 * Sends the open chat's queued messages, one per finished turn. It renders nothing and sits above the routes (inside
 * ChatProvider), so the queue keeps moving while the operator is on another page. A message is taken and sent under a
 * lock shared by all tabs, and stays stored as "sending" until the server accepts it.
 */
import { useCallback, useContext, useEffect, useRef, useState, type RefObject } from 'react'
import { isActiveStatus } from '../../api/chatRuns'
import { useHealth } from '../../api/queries'
import { hold, merge, queueKey, recover, remove, requeue, startSending, type QueuedMessage } from '../../chat/queue'
import { recordRun } from '../ask/askStore'
import { activeRunOf, ChatContext, useActiveRuns, workingChats, type ChatContextValue, type ChatState } from './chatState'
import { editingId, readQueue, updateQueue, useEditingId, useQueue, useQueueCount, useVoiceHold, voiceHolds, withSendLock } from './queueStore'

/** After the server says the chat is still busy, wait this long before asking again. */
const BUSY_RETRY_MS = 3_000
/** A new chat's run counts as the pending message's when it started no earlier than this before it (clock slack). */
const SLACK_MS = 5_000

/** What a change of the chat state means for the queues: a new chat got its id, or a turn did not complete. */
function follow(prev: ChatState, next: ChatState): void {
  // The first turn of a new chat started: what was queued behind it belongs to that chat.
  let adopted: string | null = null
  const sent = prev.pending
  if (sent && sent.sessionId === null && next.pending === null) {
    adopted = Object.values(next.runs).find((r) => r.message === sent.text && r.startedAt >= sent.at - SLACK_MS)?.sessionId ?? null
  }
  // The same on the fallback stream, whose reply carries the id (opening another chat replaces `local`).
  if (prev.streamTurn?.sessionId === null && prev.openId === null && next.openId && prev.local === next.local) adopted = next.openId
  if (adopted) {
    // A message on its way stays where its sender will look for it.
    const from = readQueue(queueKey(null))
    const waiting = from.items.filter((m) => !m.sending)
    if (waiting.length) {
      updateQueue(queueKey(adopted), (q) => merge(q, { ...from, items: waiting }))
      updateQueue(queueKey(null), (q) => waiting.reduce((left, m) => remove(left, m.id), q))
    }
  }

  if (prev.runs !== next.runs) {
    for (const run of Object.values(next.runs)) {
      const before = prev.runs[run.runId]
      if (before && isActiveStatus(before.status) && !isActiveStatus(run.status) && run.status !== 'completed') updateQueue(queueKey(run.sessionId), hold)
    }
  }
  if (next.local.length > prev.local.length && next.local.at(-1)?.role === 'error') updateQueue(queueKey(next.openId), hold)
}

/** Outlives the sender, which goes away whenever nothing waits (also while the last message is on its way). */
interface Gate {
  inFlight: boolean
  /** Not before this time (epoch ms): the server said the chat is busy. */
  notBefore: number
}

function Sender({ chat, gate, tick, wake }: { chat: ChatContextValue; gate: RefObject<Gate>; tick: number; wake: () => void }) {
  const { store, state, actions } = chat
  const health = useHealth()
  const listed = useActiveRuns()
  const queue = useQueue(queueKey(state.openId))
  const editing = useEditingId()
  const speaking = useVoiceHold()

  const ready = health.data?.sources.orchestrator
  const refused = state.refused != null && !(ready === true && health.dataUpdatedAt > state.refused.at)
  const unconfigured = ready === false || refused
  const listedRuns = listed.data

  useEffect(() => {
    if (unconfigured || gate.current.inFlight) return
    const wait = gate.current.notBefore - Date.now()
    if (wait > 0) {
      const timer = setTimeout(wake, wait)
      return () => clearTimeout(timer)
    }
    const key = queueKey(store.get().openId)
    /** The message that may go out now, judged on the newest state, not the last render's. */
    const next = (): QueuedMessage | null => {
      const s = store.get()
      const openId = s.openId
      if (queueKey(openId) !== key || voiceHolds()) return null
      if (s.pending || s.streamTurn || activeRunOf(s, openId)) return null
      // After a reload, know what the server runs before sending anything into it.
      if (s.runsSupported !== false && listedRuns === undefined) return null
      if (openId && workingChats(s, listedRuns).has(openId)) return null
      const current = readQueue(key)
      if (current.items[0]?.id === editingId()) return null
      return startSending(current).item
    }
    // A message left "sending" is looked at even when nothing can go out: only the lock tells whether it is alive.
    if (!readQueue(key).items.some((m) => m.sending) && !next()) return
    gate.current.inFlight = true
    void withSendLock(key, async () => {
      updateQueue(key, recover)
      const item = next()
      if (!item) return
      updateQueue(key, (q) => startSending(q).queue)
      const result = await actions.send(item.text)
      if (result.ok) {
        if (result.runId) recordRun(item.id, result.runId) // before it leaves the queue
        updateQueue(key, (q) => remove(q, item.id))
      } else if (result.reason === 'busy') {
        gate.current.notBefore = Date.now() + BUSY_RETRY_MS
        updateQueue(key, (q) => requeue(q, item, false))
      } else if (result.reason !== 'gone') {
        // Not delivered, or not known to be: keep his words and wait for him, saying which.
        updateQueue(key, (q) => requeue(q, result.unsure ? { ...item, unsure: true } : item, true))
      }
      // 'gone': this Console is closing; the message stays "sending" for the next lock holder.
    }).finally(() => {
      gate.current.inFlight = false
      wake()
    })
  }, [state, queue, editing, speaking, listedRuns, unconfigured, tick, store, actions, gate, wake])

  return null
}

export function QueueDrain() {
  const chat = useContext(ChatContext)
  const count = useQueueCount()
  const gate = useRef<Gate>({ inFlight: false, notBefore: 0 })
  const [tick, setTick] = useState(0)
  const wake = useCallback(() => setTick((t) => t + 1), [])
  const store = chat?.store
  useEffect(() => {
    if (!store) return
    let prev = store.get()
    return store.subscribe(() => {
      const next = store.get()
      const before = prev
      prev = next
      follow(before, next)
    })
  }, [store])
  return chat && count > 0 ? <Sender chat={chat} gate={gate} tick={tick} wake={wake} /> : null
}
