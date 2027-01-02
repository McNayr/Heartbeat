import { useEffect, useMemo, useRef, type ReactNode } from 'react'
import { ListTree, MessageSquare, Unplug } from 'lucide-react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { isActiveStatus, RunsUnsupported } from '../api/chatRuns'
import { buildTurns, defaultChat, newestFirst, PHASE_LABEL, phaseOf, type ActivityPhase } from '../components/activity/activity'
import { TurnBlock } from '../components/activity/TurnBlock'
import { runsOf, useActiveRuns, useChatSession, useChatSessions, useChatState, workingChats } from '../components/chat/chatState'
import { ElapsedSeconds } from '../components/chat/ElapsedSeconds'
import { Freshness } from '../components/page/Freshness'
import { EmptyState } from '../components/ui/EmptyState'
import { NoAnswerLine, RawDetail } from '../components/ui/NoAnswer'
import { isNoAnswer, rawText } from '../lib/noAnswer'
import { cn } from '../lib/cn'
import { MASTER_CONTROL } from '../lib/names'
import { useUrlPatch } from '../lib/urlState'

/** A chat read that failed. The browser's own words, when nothing answered, go under Details. */
function ChatsUnread({ error, title }: { error: unknown; title: string }) {
  const lost = isNoAnswer(error)
  return (
    <EmptyState tone="error" title={title} detail={lost ? undefined : rawText(error)}>
      {lost && (
        <>
          <NoAnswerLine error={error} />
          <RawDetail text={rawText(error)} />
        </>
      )}
    </EmptyState>
  )
}

/** Follow the newest step only while the list is scrolled to (about) its end. */
const BOTTOM_SLACK_PX = 32

/** `unknown`: nothing says the chat works, and what would say so is not current. */
function PhaseChip({ phase, since, unknown }: { phase: ActivityPhase; since: number | null; unknown: boolean }) {
  return (
    <span
      data-testid="activity-status"
      data-state={unknown ? 'unknown' : phase}
      title={unknown ? 'The running turns are not read or not current.' : undefined}
      className={cn(
        'flex shrink-0 items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11.5px]',
        phase === 'idle' && (unknown ? 'border-unranked/40 text-unranked' : 'border-line text-fg-4'),
        phase === 'working' && 'border-accent/40 bg-accent-soft text-fg-2',
        phase === 'approval' && 'border-unranked/40 bg-unranked/10 text-unranked',
        phase === 'stopping' && 'border-line-strong text-fg-3',
      )}
    >
      <span
        aria-hidden
        className={cn(
          'size-1.5 rounded-full',
          phase === 'idle' && (unknown ? 'bg-unranked' : 'bg-fg-4'),
          phase === 'working' && 'bg-accent anim-pulse',
          phase === 'approval' && 'bg-unranked',
          phase === 'stopping' && 'bg-fg-3',
        )}
      />
      {unknown ? 'Status unknown' : PHASE_LABEL[phase]}
      {phase !== 'idle' && since != null && (
        <>
          <span aria-hidden>·</span>
          <ElapsedSeconds since={since} title="Time since the message was sent" />
        </>
      )}
    </span>
  )
}

/**
 * Chat steps (`/chat/steps`, key 8): everything the orchestrator does in a chat, step by step. The running turn's steps
 * come live from ChatProvider; past turns from the chat's history. `?session=<id>&run=<run_id>` picks the chat and
 * highlights the run (the Chat bubble's "See all").
 */
export function ActivityView() {
  const chat = useChatState()
  const sessions = useChatSessions()
  const listed = useActiveRuns()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const patch = useUrlPatch()
  const urlSession = params.get('session')
  const urlRun = params.get('run')

  const signals = useMemo(() => workingChats({ runs: chat.runs }, listed.data, sessions.data), [chat.runs, listed.data, sessions.data])
  const ready = sessions.data !== undefined && !listed.isPending
  const fallback =
    !urlSession && ready ? defaultChat({ sessions: sessions.data ?? [], followed: Object.values(chat.runs), listed: listed.data ?? [], openId: chat.openId }) : null
  const selected = urlSession ?? fallback

  // Pin the chat it opened on in the url: the page must not jump to another chat when this turn ends.
  useEffect(() => {
    if (!urlSession && fallback) patch({ session: fallback })
  }, [urlSession, fallback, patch])

  const detail = useChatSession(chat.runsSupported === false ? null : selected)
  const runs = useMemo(() => runsOf({ runs: chat.runs }, selected), [chat.runs, selected])
  const signal = selected ? signals.get(selected) : undefined
  const turns = useMemo(() => buildTurns(detail.data?.turns ?? [], runs, signal != null), [detail.data, runs, signal])
  const liveRun = runs.filter((r) => isActiveStatus(r.status)).at(-1) ?? null
  const phase = phaseOf(liveRun, signal)
  const listedRun = listed.data?.find((r) => r.session_id === selected && r.active)
  const since = liveRun?.startedAt ?? (signal && listedRun ? listedRun.started_at * 1000 : null)

  const chats = newestFirst(sessions.data ?? [])
  const pickable = selected && !chats.some((c) => c.id === selected) ? [{ id: selected, title: detail.data?.session.title || 'This chat' }, ...chats] : chats

  // Follow the newest step while scrolled to the end; reading older steps stops the following until scrolled back.
  const bodyRef = useRef<HTMLDivElement>(null)
  const following = useRef(true)
  const stepTotal = turns.reduce((n, t) => n + t.steps.length, 0)
  useEffect(() => {
    following.current = true
  }, [selected])
  useEffect(() => {
    const el = bodyRef.current
    if (el && following.current) el.scrollTop = el.scrollHeight
  }, [stepTotal, turns.length, selected])
  // "See all" names a run: bring it into view once.
  const shownRun = useRef<string | null>(null)
  const runVisible = urlRun != null && turns.some((t) => t.run?.runId === urlRun)
  useEffect(() => {
    if (!urlRun || !runVisible || shownRun.current === urlRun) return
    shownRun.current = urlRun
    const block = [...(bodyRef.current?.querySelectorAll<HTMLElement>('[data-run]') ?? [])].find((b) => b.dataset.run === urlRun)
    if (block && typeof block.scrollIntoView === 'function') block.scrollIntoView({ block: 'nearest' })
  }, [urlRun, runVisible])

  // A failed refresh keeps what was read; each line names the source that is not current.
  const chatsPaused = sessions.fetchStatus === 'paused'
  const chatPaused = detail.fetchStatus === 'paused'
  const chatsStale = sessions.data !== undefined && (sessions.isError || chatsPaused)
  const chatStale = detail.data !== undefined && (detail.isError || chatPaused)
  // With no chat to pick, neither an unread list of chats nor one of running turns says that nothing happened.
  const listUnknown = sessions.isError || chatsPaused || listed.isError
  // "Idle" rests on the running turns alone. A retry of a never-read source clears its error, so no data counts too.
  const statusUnknown = phase === 'idle' && (listed.data === undefined || listed.isError || listed.fetchStatus === 'paused')

  const openInChat = (id: string) => {
    chat.openChat(id)
    void navigate('/chat')
  }

  const unsupported = sessions.error instanceof RunsUnsupported || chat.runsSupported === false
  let body: ReactNode
  if (unsupported) {
    body = (
      <EmptyState
        icon={Unplug}
        tone="warn"
        title="Activity is not available on this Console server"
        detail={`It needs ${MASTER_CONTROL}'s run support, which this Console server does not have yet. Chat still works.`}
      />
    )
  } else if (sessions.error && !sessions.data) {
    body = <ChatsUnread error={sessions.error} title="Could not read your chats" />
  } else if (!ready) {
    body = <p className="text-[12.5px] text-fg-4">Reading your chats…</p>
  } else if (!selected && listUnknown) {
    body = <EmptyState icon={ListTree} tone="warn" title="Steps unknown" detail={listed.isError ? 'Could not read the running turns.' : 'Could not refresh your chats.'} />
  } else if (!selected) {
    body = (
      <EmptyState icon={ListTree} title="Nothing has happened yet" detail={`Ask ${MASTER_CONTROL} something in Chat. Every step it takes to answer shows up here, as it happens.`}>
        <Link to="/chat" className="text-[12.5px] text-accent-strong hover:underline">
          Go to Chat
        </Link>
      </EmptyState>
    )
  } else if (turns.length === 0) {
    body = detail.isLoading ? (
      <p className="text-[12.5px] text-fg-4">Reading this chat…</p>
    ) : detail.error ? (
      <ChatsUnread error={detail.error} title="Could not read this chat" />
    ) : chatPaused ? (
      <EmptyState icon={ListTree} tone="warn" title="Steps unknown" detail="This chat cannot be read while the browser is offline." />
    ) : (
      <EmptyState icon={ListTree} title="No steps in this chat yet" detail={`When ${MASTER_CONTROL} works on a message in this chat, each step shows up here.`} />
    )
  } else {
    body = (
      <ol aria-label="Turns" className="mx-auto flex max-w-[980px] flex-col gap-3">
        {turns.map((turn) => (
          <li key={turn.key}>
            <TurnBlock turn={turn} selected={urlRun != null && turn.run?.runId === urlRun} onOpenChat={() => openInChat(selected)} />
          </li>
        ))}
      </ol>
    )
  }

  return (
    <section aria-label="Activity view" className="flex size-full flex-col">
      <header className="flex flex-wrap items-center gap-3 border-b border-line px-5 py-2.5">
        <h1 className="text-[14px] font-semibold tracking-[-0.01em] text-fg">Activity</h1>
        <span className="hidden truncate text-[12px] text-fg-3 lg:inline">Every step {MASTER_CONTROL} takes, as it happens</span>
        <div className="ml-auto flex min-w-0 items-center gap-2">
          <span aria-hidden className="text-[12px] text-fg-3">
            Chat
          </span>
          <select
            aria-label="Chat"
            value={selected ?? ''}
            disabled={!pickable.length}
            onChange={(e) => patch({ session: e.target.value, run: null }, { replace: false })}
            className="h-7 max-w-[300px] min-w-0 truncate rounded-md border border-line-strong bg-elevated px-2 text-[12.5px] text-fg-2 focus:border-accent/60"
          >
            {!selected && <option value="">{sessions.data === undefined || sessions.isError || chatsPaused ? 'Chats unknown' : 'No chats yet'}</option>}
            {pickable.map((c) => (
              <option key={c.id} value={c.id}>
                {signals.has(c.id) ? `● ${c.title}` : c.title}
              </option>
            ))}
          </select>
          <PhaseChip phase={phase} since={since} unknown={statusUnknown} />
          {selected && (
            <button
              type="button"
              onClick={() => openInChat(selected)}
              className="flex h-7 shrink-0 items-center gap-1.5 rounded-md border border-line-strong px-2.5 text-[12px] text-fg-2 transition-colors duration-150 hover:border-accent/50 hover:text-fg"
            >
              <MessageSquare aria-hidden className="size-3.5" />
              Open in Chat
            </button>
          )}
        </div>
      </header>
      {!unsupported && (chatsStale || chatStale) && (
        <div className="px-5 pt-2">
          {chatsStale && <Freshness at={null} failed={sessions.isError} paused={chatsPaused} what="your chats" nameWhenOld quiet />}
          {chatStale && <Freshness at={null} failed={detail.isError} paused={chatPaused} what="this chat" nameWhenOld quiet />}
        </div>
      )}
      <div
        ref={bodyRef}
        data-testid="activity-body"
        onScroll={(e) => {
          const el = e.currentTarget
          following.current = el.scrollHeight - el.scrollTop - el.clientHeight <= BOTTOM_SLACK_PX
        }}
        className="min-h-0 flex-1 overflow-y-auto px-5 py-4"
      >
        {body}
      </div>
    </section>
  )
}
