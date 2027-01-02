import { useEffect, useRef, useState } from 'react'
import { AlertTriangle, Send, Sparkles } from 'lucide-react'
import { RunsUnsupported } from '../api/chatRuns'
import { add, queueKey } from '../chat/queue'
import { useHealth } from '../api/queries'
import { isAutoCheck } from '../components/chat/autoCheck'
import { ChatSidebar, type SidebarChat, type SidebarState } from '../components/chat/ChatSidebar'
import {
  activeRunOf,
  buildConversation,
  currentStep,
  pendingOf,
  runsOf,
  streamTurnOf,
  useActiveRuns,
  useChatSession,
  useChatSessions,
  useChatState,
  workingChats,
  type ConversationRole,
} from '../components/chat/chatState'
import { LiveRunBubble, StreamBubble } from '../components/chat/LiveBubble'
import { QueuePanel } from '../components/chat/QueuePanel'
import { newQueueId, readQueue, updateQueue } from '../components/chat/queueStore'
import { SubjectCard } from '../components/chat/SubjectCard'
import { stepSummary } from '../components/chat/toolNames'
import { WorkingBar, type WorkingPhase } from '../components/chat/WorkingBar'
import { Kbd } from '../components/ui/Chip'
import { Markdown } from '../components/ui/Markdown'
import { VoiceButton, VoiceStatusLine } from '../components/voice/VoiceButton'
import { useVoiceChat, type Reply } from '../components/voice/useVoiceChat'
import { RawDetail } from '../components/ui/NoAnswer'
import { cn } from '../lib/cn'
import { isNoAnswer, rawText, readWords, useRetries } from '../lib/noAnswer'
import { MASTER_CONTROL } from '../lib/names'
import { clockTime } from '../lib/time'

/** "07:26 PM" / "19:26": the auto check chip's time, in the locale's clock like the bubbles' times, without seconds. */
const hourMinute = (ms: number) => new Date(ms).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })

/** F-MARK: a turn the Console sent on its own (an auto check) is a compact muted chip; a click shows what it asked. */
function AutoCheckChip({ text, at }: { text: string; at: number | null }) {
  const [open, setOpen] = useState(false)
  return (
    <li className="flex flex-col items-end gap-1 anim-fade-up" data-role="user" data-kind="auto-check">
      <button
        type="button"
        data-testid="chat-auto-check"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        title={open ? 'Hide what the Console asked' : `The Console asked ${MASTER_CONTROL} to read this project’s Hermes screen. Click to see the question.`}
        className="rounded-full border border-line px-2.5 py-0.5 text-[11px] text-fg-3 transition-colors duration-150 hover:border-line-strong hover:text-fg-2"
      >
        Auto check{at != null ? ` · ${hourMinute(at)}` : ''}
      </button>
      {open && <p className="max-w-[78%] whitespace-pre-wrap rounded-card border border-line px-3 py-2 text-[12px] leading-relaxed text-fg-3">{text}</p>}
    </li>
  )
}

function MessageBubble({ role, text, at, detail }: { role: ConversationRole; text: string; at: number | null; detail?: string }) {
  if (role === 'user' && isAutoCheck(text)) return <AutoCheckChip text={text} at={at} />
  if (role === 'note') {
    return (
      <li className="flex justify-center anim-fade-up" data-role="note">
        <p className="rounded-full border border-line px-3 py-0.5 text-[11.5px] text-fg-3">{text}</p>
      </li>
    )
  }
  return (
    <li className={cn('flex anim-fade-up', role === 'user' ? 'justify-end' : 'justify-start')} data-role={role}>
      <div
        className={cn(
          'max-w-[78%] rounded-card px-3.5 py-2.5 text-[13px]',
          role === 'user' && 'border border-accent/40 bg-accent-soft text-fg',
          role === 'assistant' && 'glass text-fg-2',
          role === 'error' && 'border border-attention/40 bg-attention-soft text-fg',
        )}
      >
        {role === 'assistant' ? <Markdown source={text} /> : <p className="whitespace-pre-wrap">{text}</p>}
        {detail && <RawDetail text={detail} className="mt-1" />}
        {at != null && <div className="mt-1 text-right font-mono text-[10px] text-fg-4">{clockTime(new Date(at).toISOString())}</div>}
      </div>
    </li>
  )
}

const firstLine = (text: string) => {
  const line = text.split('\n').find((l) => l.trim()) ?? ''
  return line.length > 80 ? `${line.slice(0, 79)}…` : line
}

/** The newest reply in the conversation, for voice to say. */
function newestReply(items: ReturnType<typeof buildConversation>): Reply | null {
  for (let i = items.length - 1; i >= 0; i--) {
    const item = items[i]!
    if (item.kind === 'message' && item.role === 'assistant') return { key: item.key, text: item.text, at: item.at }
  }
  return null
}

export function ChatView() {
  const chat = useChatState()
  const health = useHealth()
  const sessions = useChatSessions()
  const activeRuns = useActiveRuns()
  const history = useChatSession(chat.runsSupported === false ? null : chat.openId)
  const [draft, setDraft] = useState('')
  const listRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)

  // /api/health `sources.orchestrator`: false → banner + disabled composer before any send; true → composer enabled;
  // absent/unknown → rely on the 503 path. A 503 is forgotten by Retry, or by a later health poll reporting true.
  const orchestratorReady = health.data?.sources.orchestrator
  const refused = chat.refused
  const sendRefused = refused != null && !(orchestratorReady === true && health.dataUpdatedAt > refused.at)
  const unconfigured = orchestratorReady === false || sendRefused
  const orchestratorState = unconfigured ? 'unconfigured' : orchestratorReady === true ? 'ready' : 'unknown'

  const openId = chat.openId
  const run = activeRunOf(chat, openId)
  const turn = streamTurnOf(chat, openId)
  const pending = pendingOf(chat, openId)
  const phase: WorkingPhase = run ? (run.status === 'waiting_for_approval' ? 'approval' : run.status === 'stopping' ? 'stopping' : 'working') : turn || pending ? 'working' : 'idle'
  const since = run?.startedAt ?? turn?.startedAt ?? pending?.at ?? null
  const doing = run ? currentStep(run) : null
  const lastLine = turn?.progress.at(-1)
  const current = doing ? stepSummary(doing) : lastLine ? stepSummary({ kind: 'tool', tool: lastLine.tool, label: lastLine.preview }) : null
  const busy = phase !== 'idle' || chat.streamTurn != null || chat.pending != null
  const disabled = unconfigured

  const items = buildConversation({ history: history.data?.messages ?? [], runs: runsOf(chat, openId), local: chat.local, pending, streamTurn: turn })
  // F-CARD: the project this chat is about (GET /api/chat/sessions/{id} `subject`), for the card above the messages.
  const subject = openId ? (history.data?.subject ?? null) : null

  // The sidebar: the server's chats plus the open one while the server does not list it yet; working chats first.
  const signals = workingChats(chat, activeRuns.data, sessions.data)
  // Also true for a turn the server runs that this tab has not attached to yet (just after a reload).
  const working = busy || (openId != null && signals.has(openId))
  const chats: SidebarChat[] = (sessions.data ?? []).map((s) => ({ id: s.id, title: s.title, startedAt: s.started_at, signal: signals.get(s.id) ?? null }))
  if (openId && chat.runsSupported !== false && sessions.data && !chats.some((c) => c.id === openId)) {
    const first = runsOf(chat, openId)[0]
    chats.push({ id: openId, title: history.data?.session.title || firstLine(first?.message ?? '') || 'New chat', startedAt: first ? first.startedAt / 1000 : null, signal: signals.get(openId) ?? null })
  }
  chats.sort((a, b) => Number(b.signal != null) - Number(a.signal != null) || (b.startedAt ?? Number.MAX_SAFE_INTEGER) - (a.startedAt ?? Number.MAX_SAFE_INTEGER))
  const retries = useRetries(sessions.error)
  const sidebarState: SidebarState = sessions.data
    ? { kind: 'ready', failed: sessions.isError, paused: sessions.fetchStatus === 'paused' }
    : sessions.error instanceof RunsUnsupported || (chat.runsSupported === false && !sessions.isLoading)
      ? { kind: 'unavailable' }
      : sessions.error
        ? isNoAnswer(sessions.error)
          ? { kind: 'error', message: readWords(retries), raw: rawText(sessions.error) }
          : { kind: 'error', message: rawText(sessions.error) }
        : { kind: 'loading' }

  const stepCount = run?.steps.length ?? 0
  const approvalShown = run?.approval != null
  useEffect(() => {
    listRef.current?.scrollTo({ top: listRef.current.scrollHeight })
  }, [items.length, stepCount, approvalShown, turn, openId])

  const enqueue = (sessionId: string | null, text: string) => updateQueue(queueKey(sessionId), (q) => add(q, text, newQueueId(), Date.now()))

  /** Sends now when the chat is free; while it works (or others wait their turn) the words join the queue. */
  const deliver = async (text: string): Promise<boolean> => {
    const waiting = readQueue(queueKey(openId))
    if (working || (waiting.items.length > 0 && !waiting.held)) {
      enqueue(openId, text)
      return true
    }
    const result = await chat.send(text)
    if (!result.ok && result.reason === 'busy') {
      enqueue(openId, text) // the server already runs a turn here: never interrupt it
      return true
    }
    return result.ok
  }

  const submit = async () => {
    const text = draft.trim()
    if (!text || disabled) return
    setDraft('')
    voice.typedSent() // typed instead of repeated
    await deliver(text)
  }

  // Part 3: talk with her. His spoken words are sent like typed ones; approvals stay buttons (the fallback stream's
  // OK counts as waiting until its turn ends: only the card knows when it was answered).
  const voice = useVoiceChat({
    busy,
    typing: draft !== '',
    approval: run?.approval != null || run?.status === 'waiting_for_approval' || (turn?.approvals.length ?? 0) > 0,
    latestReply: newestReply(items),
    send: deliver,
    blocked: unconfigured ? 'The chat isn’t set up yet, so voice can’t start.' : null,
  })

  return (
    <section
      aria-label="Chat view"
      className="flex size-full"
      data-orchestrator={orchestratorState}
      onPointerDown={(e) => {
        // a click anywhere stops her talking (the voice button has its own click)
        if (voice.view.phase === 'speaking' && !(e.target instanceof Element && e.target.closest('[data-voice-button]'))) voice.stopSpeaking()
      }}
    >
      {/* F-AUTO: only this click arms the auto check; Activity's "open in chat", a reload and New chat stay quiet. */}
      <ChatSidebar chats={chats} openId={openId} state={sidebarState} onOpen={chat.openFromSidebar} onNew={chat.newChat} />

      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex items-center gap-3 border-b border-line px-5 py-2.5">
          <h1 className="text-[14px] font-semibold tracking-[-0.01em] text-fg">{MASTER_CONTROL}</h1>
          <span className="hidden truncate text-[12px] text-fg-3 lg:inline">Hermes `orchestrator` profile · plans and dispatches across runtimes</span>
          <span className="ml-auto flex shrink-0 items-center gap-2 font-mono text-[11px] text-fg-3" title="This chat's session id">
            session
            <span className={cn('rounded-[4px] border border-line-strong px-1.5 leading-[18px]', openId ? 'text-fg-2' : 'text-fg-4')} data-testid="chat-session-id">
              {openId ?? 'new'}
            </span>
          </span>
        </div>

        <WorkingBar phase={phase} who={voice.name} since={since} current={current} onStop={run ? () => void chat.stop() : undefined} />

        {unconfigured && (
          <div role="alert" data-testid="chat-unconfigured" className="mx-5 mt-4 flex items-start gap-3 rounded-card border border-unranked/40 bg-unranked/10 px-4 py-3 anim-fade-up">
            <AlertTriangle className="mt-0.5 size-4 shrink-0 text-unranked" aria-hidden />
            <div className="min-w-0 text-[12.5px] leading-relaxed">
              <div className="font-semibold text-fg">{MASTER_CONTROL} not configured yet</div>
              <div className="text-fg-2">
                {orchestratorReady === false ? (
                  <>
                    <code className="font-mono text-[11.5px]">GET /api/health</code> reports <code className="font-mono text-[11.5px]">orchestrator: false</code>.
                  </>
                ) : (
                  <>
                    <code className="font-mono text-[11.5px]">POST {refused?.path ?? '/api/chat'}</code> answered 503.
                  </>
                )}{' '}
                The chat bridge to the Hermes <code className="font-mono text-[11.5px]">orchestrator</code> profile (task C3) is not wired on this machine. The composer stays disabled until it is.
              </div>
              <button
                type="button"
                onClick={() => {
                  chat.clearRefused()
                  void health.refetch()
                }}
                className="mt-2 rounded-md border border-line-strong bg-tint/5 px-2 py-0.5 text-[11.5px] text-fg-2 transition-colors duration-150 hover:text-fg"
              >
                Retry
              </button>
            </div>
          </div>
        )}

        {subject && (
          <div className="px-5 pt-3">
            <SubjectCard key={subject.lane} subject={subject} />
          </div>
        )}

        <div ref={listRef} className="min-h-0 flex-1 overflow-y-auto px-5 py-4" aria-live="polite" aria-label="Messages">
          {items.length === 0 && !unconfigured && !history.isLoading && (
            <div className="mx-auto mt-10 max-w-[520px] text-center anim-fade-up">
              <div className="mx-auto flex size-10 items-center justify-center rounded-full border border-accent/40 bg-accent-soft">
                <Sparkles className="size-4 text-accent-strong" aria-hidden />
              </div>
              <h2 className="mt-3 text-[14px] font-semibold text-fg">Ask {MASTER_CONTROL}</h2>
              <p className="mt-1 text-[12.5px] leading-relaxed text-fg-3">
                It reads the Heartbeat portfolio, creates kanban cards and hands work to Hermes workers and the coding agents installed on this machine, per the routing policy. Remote, production and money actions stay gated.
              </p>
              <div className="mt-3 flex flex-wrap justify-center gap-1.5">
                {['What should I resume first?', 'Status of heartbeat-console', 'Plan the Herdr install'].map((s) => (
                  <button
                    key={s}
                    type="button"
                    onClick={() => {
                      setDraft(s)
                      inputRef.current?.focus()
                    }}
                    className="rounded-full border border-line-strong bg-tint/[0.03] px-2.5 py-1 text-[11.5px] text-fg-2 transition-colors duration-150 hover:border-accent/50 hover:text-fg"
                  >
                    {s}
                  </button>
                ))}
              </div>
            </div>
          )}
          {history.isError && openId && chat.runsSupported !== false && items.length === 0 && (
            <p role="status" data-testid="chat-history-error" className="mx-auto max-w-[520px] text-center text-[12px] text-fg-4">
              This chat's earlier messages could not be read. New messages still go to it.
            </p>
          )}
          <ol className="mx-auto flex max-w-[860px] flex-col gap-3">
            {items.map((item) =>
              item.kind === 'run' ? (
                <LiveRunBubble key={item.key} run={item.run} />
              ) : item.kind === 'stream' ? (
                <StreamBubble key={item.key} turn={item.turn} />
              ) : (
                <MessageBubble key={item.key} role={item.role} text={item.text} at={item.at} detail={item.detail} />
              ),
            )}
          </ol>
        </div>

        <form
          className="border-t border-line px-5 py-3"
          onSubmit={(e) => {
            e.preventDefault()
            void submit()
          }}
        >
          <div className={cn('glass mx-auto flex max-w-[860px] items-end gap-2 rounded-card p-2 transition-colors duration-150 focus-within:border-accent/60', disabled && 'opacity-60')}>
            <textarea
              ref={inputRef}
              rows={2}
              value={draft}
              disabled={disabled}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault()
                  void submit()
                }
              }}
              placeholder={unconfigured ? `Composer disabled — ${MASTER_CONTROL} not configured` : working ? `${voice.name ?? MASTER_CONTROL} is working… (Enter adds to the queue)` : `Message ${MASTER_CONTROL}…  (Enter to send, Shift+Enter for newline)`}
              aria-label="Message"
              data-testid="chat-composer"
              className="min-h-[40px] flex-1 resize-none bg-transparent px-2 py-1 text-[13px] text-fg placeholder:text-fg-4 focus:outline-none"
            />
            <VoiceButton view={voice.view} name={voice.name} onPress={voice.press} />
            <button
              type="submit"
              disabled={disabled || !draft.trim()}
              aria-label="Send"
              data-testid="chat-send"
              className="flex h-8 items-center gap-1.5 rounded-md bg-accent px-3 text-[12.5px] font-medium text-on-accent transition-colors duration-150 hover:bg-accent-strong disabled:bg-tint/10 disabled:text-fg-4"
            >
              <Send className="size-3.5" aria-hidden />
              Send
            </button>
          </div>
          <QueuePanel sessionId={openId} working={working} onStop={run ? () => void chat.stop() : undefined} />
          <div className="mx-auto mt-1.5 flex max-w-[860px] items-center gap-2 text-[10.5px] text-fg-4">
            <Kbd>Enter</Kbd> send <Kbd>Shift</Kbd>+<Kbd>Enter</Kbd> newline
            <VoiceStatusLine view={voice.view} name={voice.name} />
            {chat.notice && (
              <span role="status" data-testid="chat-notice" className="ml-auto text-[11.5px] text-unranked">
                {chat.notice}
              </span>
            )}
          </div>
        </form>
      </div>
    </section>
  )
}
