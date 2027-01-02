import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { api, ApiError } from '../api/client'
import { ChatBusy, ChatRunError, chatKeys, getRun, getSession, isActiveStatus, listRuns, RunsUnsupported, startRun, stopRun, streamRun } from '../api/chatRuns'
import { ChatStreamError, ChatStreamUnavailable, streamChat } from '../api/chatStream'
import { qk } from '../api/queries'
import type { ChatRequest, ChatResponse, ChatRun, Health } from '../api/types'
import { autoCheckPrompt, autoCheckSkip, checkAgent, laneQueryKey } from '../components/chat/autoCheck'
import {
  activeRunOf,
  applyRunEvent,
  ChatContext,
  ChatStore,
  initialChatState,
  markLost,
  mergeDetail,
  runFromSummary,
  runsOf,
  useActiveRuns,
  useChatSession,
  withStreamUpdate,
  type ChatActions,
  type ConversationRole,
  type SendResult,
} from '../components/chat/chatState'
import { isNoAnswer, NO_ANSWER, RESTARTING, sendWords } from '../lib/noAnswer'

const STORAGE_KEY = 'hb.chat.session'
const BUSY = 'This chat is still working'
/**
 * A dropped run stream is re-attached until the run ends, however long the Console is away (a restart): each wait is
 * RETRY_MS longer, up to RETRY_MS * RETRY_STEPS. Giving up would strand a turn that finished meanwhile, since the
 * active-runs list no longer names it.
 */
const RETRY_STEPS = 5
const RETRY_MS = 1_000

// localStorage may be missing (Node test runners) or refuse access (privacy settings): the chat then just isn't kept.
function readOpenId(): string | null {
  try {
    return globalThis.localStorage?.getItem(STORAGE_KEY) ?? null
  } catch {
    return null
  }
}

function writeOpenId(id: string | null): void {
  try {
    if (id) globalThis.localStorage?.setItem(STORAGE_KEY, id)
    else globalThis.localStorage?.removeItem(STORAGE_KEY)
  } catch {
    // not kept across reloads, nothing else breaks
  }
}

const describe = (e: unknown): string => (e instanceof Error ? e.message : String(e))

function sleep(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    const timer = setTimeout(resolve, ms)
    signal.addEventListener('abort', () => {
      clearTimeout(timer)
      resolve()
    })
  })
}

let localSeq = 0

/**
 * Holds the Console's chat above the routes: the open chat (kept in localStorage `hb.chat.session`), the runs it
 * follows and the fallback turn. Streams live here, so leaving the Chat page or opening Activity never cuts a turn
 * off; a reload re-attaches through GET /api/chat/runs?active=1. Mounted in App's Providers, inside LiveProvider.
 */
export function ChatProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient()
  const [store] = useState(() => new ChatStore(initialChatState(readOpenId())))
  // The one subscription. Through useState, not useSyncExternalStore: stream events arrive outside React events, and
  // this way a burst of them (a delta followed by done) renders once, not once each. It is this component's first
  // effect, so it is in place before any effect or event can update the store: nothing to catch up on.
  const [state, setState] = useState(store.get)
  useEffect(() => store.subscribe(() => setState(store.get())), [store])
  const lifetime = useRef<AbortController | null>(null)
  const followers = useRef(new Map<string, AbortController>())
  const finished = useRef(new Set<string>())
  // F-AUTO: bumped by every open and New chat, so only the latest sidebar click's check may still send.
  const armed = useRef(0)
  const activeRuns = useActiveRuns()
  // Keeps the open chat's history observed, so it refetches when a turn ends even while the Chat page is closed.
  useChatSession(state.runsSupported === false ? null : state.openId)

  const actions = useMemo<ChatActions & { follow: (run: ChatRun, opts: { detail: boolean }) => void }>(() => {
    const addLocal = (role: ConversationRole, text: string, detail?: string) =>
      store.update((s) => ({ ...s, local: [...s.local, { id: `local-${Date.now()}-${localSeq++}`, role, text, at: Date.now(), ...(detail ? { detail } : {}) }] }))

    /** A send that failed: plain words when nothing answered, never that it was not sent. */
    const addFailure = (e: unknown): SendResult => {
      // A lost stream: the message may have arrived, and only the reply was lost.
      const lost = e instanceof ChatStreamError || e instanceof ChatStreamUnavailable ? e.lostReply : undefined
      const unanswered = lost === 'no-answer' || isNoAnswer(e)
      if (lost === 'broke-off') addLocal('error', `${NO_ANSWER} ${RESTARTING} The reply did not arrive.`, describe(e))
      else if (unanswered) addLocal('error', sendWords('your message'), describe(e))
      else addLocal('error', describe(e)) // a clean end or an error answer: its own words say what happened
      const unsure = lost !== undefined || unanswered || (e instanceof ChatStreamError && e.maybeSent)
      return { ok: false, reason: 'error', ...(unsure ? { unsure: true } : {}) }
    }

    /** A run ended (or vanished): refetch the chats, the runs, the open chat, and what the orchestrator may have changed. */
    const settle = (runId: string) => {
      finished.current.add(runId)
      void qc.invalidateQueries({ queryKey: chatKeys.all })
      void qc.invalidateQueries({ queryKey: qk.board })
      void qc.invalidateQueries({ queryKey: qk.agents })
    }

    const follow = (run: ChatRun, { detail }: { detail: boolean }) => {
      const runId = run.run_id
      const life = lifetime.current
      if (!life || life.signal.aborted || followers.current.has(runId)) return
      const controller = new AbortController()
      followers.current.set(runId, controller)
      store.update((s) => (s.runs[runId] ? s : { ...s, runs: { ...s.runs, [runId]: runFromSummary(run) } }))
      void (async () => {
        let needDetail = detail
        let failures = 0
        try {
          while (!controller.signal.aborted) {
            try {
              if (needDetail) {
                const d = await getRun(runId)
                if (controller.signal.aborted) return
                store.updateRun(runId, (r) => mergeDetail(r, d, Date.now()))
                if (!isActiveStatus(d.status)) return settle(runId)
                needDetail = false
              }
              await streamRun(runId, {
                after: store.get().runs[runId]?.lastSeq ?? -1,
                signal: controller.signal,
                onEvent: (e) => {
                  failures = 0
                  store.updateRun(runId, (r) => applyRunEvent(r, e, Date.now()))
                  if (e.event === 'status' || e.event === 'approval') void qc.invalidateQueries({ queryKey: chatKeys.runs(true) })
                },
              })
              return settle(runId)
            } catch (e) {
              if (controller.signal.aborted) return
              if (e instanceof ChatRunError && e.status === 404) {
                store.updateRun(runId, (r) => markLost(r, Date.now()))
                return settle(runId)
              }
              failures = Math.min(failures + 1, RETRY_STEPS)
              await sleep(RETRY_MS * failures, controller.signal)
              needDetail = true // a done may have gone by while the stream was down
            }
          }
        } finally {
          if (followers.current.get(runId) === controller) followers.current.delete(runId)
        }
      })()
    }

    const runsSupported = async (): Promise<boolean | null> => {
      const known = store.get().runsSupported
      if (known !== null) return known
      try {
        await qc.fetchQuery({ queryKey: chatKeys.runs(true), queryFn: () => listRuns({ active: true }), retry: false })
        store.update((s) => (s.runsSupported === null ? { ...s, runsSupported: true } : s))
      } catch (e) {
        if (e instanceof RunsUnsupported) store.update((s) => ({ ...s, runsSupported: false }))
      }
      return store.get().runsSupported
    }

    const showReply = (res: ChatResponse, from: string | null) => {
      store.update((s) => (s.openId === from ? { ...s, openId: res.session_id || s.openId } : s))
      if (store.get().openId === (res.session_id || from)) addLocal('assistant', res.reply)
    }

    // POST /api/chat: the path before streaming existed; still the last fallback.
    const sendWithoutStream = async (req: ChatRequest, from: string | null): Promise<SendResult> => {
      try {
        showReply(await api.chat(req), from)
        void qc.invalidateQueries({ queryKey: qk.board })
        void qc.invalidateQueries({ queryKey: qk.agents })
        return { ok: true }
      } catch (e) {
        if (e instanceof ApiError && e.status === 503) {
          store.update((s) => ({ ...s, refused: { at: Date.now(), path: '/api/chat' } }))
          return { ok: false, reason: 'refused' }
        }
        return addFailure(e)
      }
    }

    // POST /api/chat/stream: the fallback for a backend without the Runs API.
    const sendByStream = async (text: string, from: string | null): Promise<SendResult> => {
      addLocal('user', text)
      const signal = lifetime.current?.signal
      const req: ChatRequest = { message: text, ...(from ? { session_id: from } : {}) }
      store.update((s) => ({ ...s, streamTurn: { sessionId: from, startedAt: Date.now(), progress: [], approvals: [], text: '' } }))
      let streamed = '' // reply text shown so far, kept if the turn fails mid-stream
      try {
        const res = await streamChat(
          req,
          (u) => {
            if (u.kind === 'delta') streamed += u.text
            const now = Date.now()
            store.update((s) => ({ ...s, streamTurn: withStreamUpdate(s.streamTurn, u, now) }))
          },
          { signal },
        )
        showReply(res, from)
        return { ok: true }
      } catch (e) {
        if (signal?.aborted) return { ok: false, reason: 'gone' }
        // Only a message that was not taken goes out again by itself.
        if (e instanceof ChatStreamUnavailable && !e.lostReply) return await sendWithoutStream(req, from)
        if (streamed.trim()) addLocal('assistant', streamed)
        return addFailure(e)
      } finally {
        if (!signal?.aborted) store.update((s) => ({ ...s, streamTurn: null }))
      }
    }

    const send = async (raw: string): Promise<SendResult> => {
      const text = raw.trim()
      if (!text) return { ok: false, reason: 'empty' }
      const s = store.get()
      const from = s.openId
      if (s.streamTurn || s.pending || activeRunOf(s, from)) return { ok: false, reason: 'busy' }
      store.update((st) => ({ ...st, notice: null, pending: { sessionId: from, text, at: Date.now() } }))
      if ((await runsSupported()) === false) {
        store.update((st) => ({ ...st, pending: null }))
        return sendByStream(text, from)
      }
      try {
        const run = await startRun(text, from)
        store.update((st) => ({
          ...st,
          pending: null,
          openId: st.openId === from ? run.session_id : st.openId,
          runs: { ...st.runs, [run.run_id]: runFromSummary(run, text) },
        }))
        follow(run, { detail: false })
        void qc.invalidateQueries({ queryKey: chatKeys.all }) // the sidebar gets the chat, the rail its dot
        return { ok: true, runId: run.run_id }
      } catch (e) {
        store.update((st) => ({ ...st, pending: null }))
        if (e instanceof RunsUnsupported) {
          store.update((st) => ({ ...st, runsSupported: false }))
          return sendByStream(text, from)
        }
        if (e instanceof ChatBusy) {
          store.update((st) => ({ ...st, notice: BUSY }))
          if (e.runId && from) follow({ run_id: e.runId, session_id: from, status: 'running', active: true, message: '', started_at: Date.now() / 1000, ended_at: null, current: null, step_count: 0, error: null }, { detail: true })
          void qc.invalidateQueries({ queryKey: chatKeys.runs(true) })
          return { ok: false, reason: 'busy' }
        }
        addLocal('user', text)
        if (e instanceof ChatRunError && e.status === 503) {
          store.update((st) => ({ ...st, refused: { at: Date.now(), path: '/api/chat/runs' } }))
          return { ok: false, reason: 'refused' }
        }
        return addFailure(e)
      }
    }

    const stop = async () => {
      const s = store.get()
      const run = activeRunOf(s, s.openId)
      if (!run || run.status === 'stopping') return
      const before = run.status
      store.updateRun(run.runId, (r) => ({ ...r, status: 'stopping' }))
      try {
        await stopRun(run.runId)
      } catch (e) {
        if (e instanceof ChatRunError && e.status === 409) return // it finished meanwhile; its done event says how
        if (e instanceof ChatRunError && e.status === 404) {
          store.updateRun(run.runId, (r) => markLost(r, Date.now()))
          return settle(run.runId)
        }
        store.updateRun(run.runId, (r) => (r.status === 'stopping' ? { ...r, status: before } : r))
        store.update((st) => ({ ...st, notice: `Could not stop the turn: ${isNoAnswer(e) ? sendWords('the stop') : describe(e)}` }))
      }
    }

    const openChat = (id: string) => {
      armed.current += 1 // a check armed by an earlier click is dropped
      store.update((s) => (s.openId === id ? s : { ...s, openId: id, local: [], notice: null }))
    }
    const newChat = () => {
      armed.current += 1
      store.update((s) => (s.openId === null && s.local.length === 0 ? s : { ...s, openId: null, local: [], notice: null }))
    }
    const clearRefused = () => store.update((s) => (s.refused ? { ...s, refused: null } : s))

    /**
     * F-AUTO: once the chat's detail and its lane are read (the same queries the Chat page shows), one read-only turn
     * asks the orchestrator what the project's Hermes is doing (F-PROMPT), through `send` like any turn. It skips a
     * chat about no project or with no Hermes running, a working chat, one checked in the last 5 minutes, and an
     * orchestrator the Console knows is not configured. A later click, open or New chat drops it.
     */
    const autoCheck = async (id: string, arm: number) => {
      const still = () => armed.current === arm && store.get().openId === id && lifetime.current?.signal.aborted === false
      try {
        const detail = await qc.fetchQuery({ queryKey: chatKeys.session(id), queryFn: () => getSession(id), staleTime: 0 })
        const subject = detail.subject ?? null
        if (!subject || !still()) return
        const { lane } = await qc.fetchQuery({ queryKey: laneQueryKey(subject.lane), queryFn: () => api.lane(subject.lane), staleTime: 0 })
        if (!still()) return
        const s = store.get()
        if (s.refused || qc.getQueryData<Health>(qk.health)?.sources.orchestrator === false) return
        const working = s.streamTurn != null || s.pending != null || activeRunOf(s, id) != null || detail.session.active_run_id != null
        const sent = [
          ...detail.messages.filter((m) => m.role === 'user').map((m) => ({ text: m.text, at: m.at != null ? m.at * 1000 : null })),
          ...runsOf(s, id).map((r) => ({ text: r.message, at: r.startedAt })),
        ]
        const agent = checkAgent(lane)
        if (autoCheckSkip({ subject, lane, working, sent, now: Date.now() }) !== null || !agent) return
        await send(autoCheckPrompt(lane.name, agent.address))
      } catch {
        // no check: the chat's history and its card show what could not be read
      }
    }

    const openFromSidebar = (id: string) => {
      openChat(id)
      void autoCheck(id, armed.current)
    }

    return { send, stop, openChat, openFromSidebar, newChat, clearRefused, follow }
  }, [qc, store])

  // The provider's lifetime: aborts every stream when the Console goes away (and on StrictMode's test unmount).
  useEffect(() => {
    const controller = new AbortController()
    lifetime.current = controller
    const running = followers.current
    return () => {
      controller.abort()
      for (const c of running.values()) c.abort()
      running.clear()
    }
  }, [])

  useEffect(() => {
    if (activeRuns.data) store.update((s) => (s.runsSupported === true ? s : { ...s, runsSupported: true }))
    else if (activeRuns.error instanceof RunsUnsupported) store.update((s) => (s.runsSupported === false ? s : { ...s, runsSupported: false }))
  }, [activeRuns.data, activeRuns.error, store])

  // Attach to every run the hub says is active (after a reload, or one another tab started). Keyed on the fetch time:
  // an unchanged list keeps its identity, and a follower that gave up must be re-attached by the next poll.
  useEffect(() => {
    for (const run of activeRuns.data ?? []) {
      if (run.active && !finished.current.has(run.run_id)) actions.follow(run, { detail: true })
    }
  }, [activeRuns.data, activeRuns.dataUpdatedAt, actions])

  useEffect(() => writeOpenId(state.openId), [state.openId])

  // The open chat's finished runs, for a page that was not there when they ended (a reload): a reply the history does
  // not hold yet, and how a lost or failed turn ended. buildConversation drops what the history already shows.
  useEffect(() => {
    const id = state.openId
    if (!id || state.runsSupported !== true) return
    let gone = false
    void (async () => {
      try {
        const ended = (await listRuns()).filter((r) => r.session_id === id && !r.active && !store.get().runs[r.run_id])
        const details = await Promise.all(ended.map((r) => getRun(r.run_id)))
        if (gone) return
        store.update((s) => {
          const fresh = details.filter((d) => !s.runs[d.run_id] && !isActiveStatus(d.status))
          if (!fresh.length) return s
          return { ...s, runs: { ...s.runs, ...Object.fromEntries(fresh.map((d) => [d.run_id, mergeDetail(runFromSummary(d), d, Date.now())])) } }
        })
      } catch {
        // the history still shows the chat
      }
    })()
    return () => {
      gone = true
    }
  }, [state.openId, state.runsSupported, store])

  const anyActive =
    state.streamTurn != null ||
    Object.values(state.runs).some((r) => isActiveStatus(r.status)) ||
    (activeRuns.data ?? []).some((r) => r.active && (state.runs[r.run_id] == null || isActiveStatus(state.runs[r.run_id]!.status)))
  useEffect(() => {
    const base = document.title.replace(/^● /, '')
    document.title = anyActive ? `● ${base}` : base
  }, [anyActive])
  useEffect(
    () => () => {
      document.title = document.title.replace(/^● /, '')
    },
    [],
  )

  const value = useMemo(() => ({ store, state, actions }), [store, state, actions])
  return <ChatContext.Provider value={value}>{children}</ChatContext.Provider>
}
