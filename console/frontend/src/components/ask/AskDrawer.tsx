/**
 * "Ask Master Control" from any page: a drawer opened with "." or the top bar. It says what he is looking at, offers
 * ready questions, and sends through the chat queue only when he presses Send. See docs/ASK_DRAWER.md.
 */
import { useEffect, useRef } from 'react'
import { Send, X } from 'lucide-react'
import { Link, useLocation } from 'react-router'
import { isActiveStatus } from '../../api/chatRuns'
import { useHealth } from '../../api/queries'
import { add, QUEUE_PREFIX, queueKey } from '../../chat/queue'
import { MASTER_CONTROL } from '../../lib/names'
import { activeRunOf, useActiveRuns, useChatSession, useChatState, workingChats } from '../chat/chatState'
import { newQueueId, readQueue, updateQueue, useQueue, useQueueCount } from '../chat/queueStore'
import { Kbd } from '../ui/Chip'
import { Markdown } from '../ui/Markdown'
import { closeAsk, fillDraft, keepFailed, NO_NAME, openAsk, otherThanScreen, pageSubject, pinScreen, putBack, sameItem, seeAddress, setDraft, settleSent, startNew, startSend, useAsk, type AskOffer, type AskSent, type PinnedAbout, type Subject } from './askStore'
import { pageName, safeLink, useScreenItem, withContext } from './context'

const QUESTIONS = ['Explain this', 'What changed?', 'What should I do?']

/** The items of failed sends that may have arrived. A kept entry holds the same `about` object it was given. */
const maybeSent = new WeakSet<PinnedAbout>()

/** Whether a key press belongs to something he is typing in. */
function isTyping(el: EventTarget | null): boolean {
  return el instanceof Element && el.closest('input, textarea, select, [contenteditable]:not([contenteditable="false"]), [role="textbox"], [role="combobox"]') != null
}

/** A dialog that takes over the screen keeps its own keys. */
const modalOpen = () => document.querySelector('[aria-modal="true"]') != null

export function AskDrawer() {
  const { open } = useAsk()

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== '.' || e.metaKey || e.ctrlKey || e.altKey || e.repeat || e.isComposing || e.defaultPrevented) return
      if (isTyping(e.target) || modalOpen()) return
      e.preventDefault() // or the "." lands in the box that takes the focus
      openAsk()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  useEffect(() => {
    if (!open) return
    // Capture phase: Esc closes the drawer and not also a panel behind it. What lies over the drawer is marked
    // `data-over-ask` and keeps its own Esc.
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || e.isComposing || modalOpen()) return
      if (e.target instanceof Element && e.target.closest('[data-over-ask]')) return
      const inside = e.target instanceof Element && e.target.closest('[data-ask-drawer]') != null
      if (!inside && isTyping(e.target)) return
      e.preventDefault()
      e.stopPropagation()
      closeAsk()
    }
    window.addEventListener('keydown', onKey, true)
    return () => window.removeEventListener('keydown', onKey, true)
  }, [open])

  return open ? <Panel /> : null
}

/** What he reads for a subject. The link is added when another one shown with it has the same title. */
function subjectName(on: Subject, beside: Subject[] = []): string {
  if (on.title === undefined) return pageSubject(on.page)
  const twin = beside.some((b) => b.title === on.title && !sameItem(b, on))
  const link = twin ? safeLink(on.link) : undefined
  return `“${on.title}”${link ? ` (${link})` : ''}`
}

function Panel() {
  const { draft, filled, about, offer, kept, sent, focusTick } = useAsk()
  const chat = useChatState()
  const listed = useActiveRuns()
  const health = useHealth()
  const location = useLocation()
  const screenItem = useScreenItem()
  const boxRef = useRef<HTMLTextAreaElement>(null)

  // The search box writes `?q=` into the address; that is not moving somewhere else.
  const params = new URLSearchParams(location.search)
  params.delete('q')
  const address = `${location.pathname}?${params.toString()}`
  const empty = draft.trim() === ''
  useEffect(() => seeAddress(address), [address, about, empty])
  useEffect(() => boxRef.current?.focus(), [focusTick])

  const page = pageName(location.pathname)
  // What he is looking at, to be kept with words he starts now.
  const here: PinnedAbout = { ...(screenItem ?? { page }), at: address, fromScreen: true }
  useEffect(() => pinScreen(here))
  // What the message is about: the pin of the words in the box, else the screen.
  const pin = about ?? here
  const item = pin.page === undefined ? pin : null
  const saidPage = pin.page ?? page
  const elsewhere = pin.page === undefined ? pin.at != null && pin.at !== address : pin.page !== page || screenItem != null
  const subject = subjectName(pin)
  // A request from `openAsk` is offered unless the words in the box are already about its item. Otherwise a new message
  // about the screen is offered while his words, or a ready question he clicked, are about something else.
  const named = offer?.about && (empty || !sameItem(offer.about, pin)) ? offer : null
  // `at` is null for the one render before a named item's address is noted: no offer flashes up then.
  const moved = !empty && pin.at !== null && (offer != null || draft !== filled) && otherThanScreen(pin, here)
  const offered: AskOffer | null = named ?? (moved ? { text: offer && !offer.about ? offer.text : '', about: null } : null)
  const offeredOn = offered && (offered.about ?? here)

  const ready = health.data?.sources.orchestrator
  const unconfigured = ready === false || (chat.refused != null && !(ready === true && health.dataUpdatedAt > chat.refused.at))
  const canSend = draft.trim() !== '' && !unconfigured && sent?.phase !== 'sending'

  /** The same rule as the Chat page: send when the chat is free, otherwise join its queue. */
  const submit = async () => {
    if (!canSend) return
    const typed = draft
    const text = withContext(typed.trim(), saidPage, item)
    const openId = chat.openId
    const was = { ...pin, at: pin.at ?? address }
    const record: AskSent = { key: Date.now(), text, sessionId: openId, queueId: null, runId: null, phase: 'sending' }
    const enqueue = () => {
      const id = newQueueId()
      updateQueue(queueKey(openId), (q) => add(q, text, id, Date.now()))
      settleSent(record.key, { phase: 'queued', queueId: id })
    }
    startSend(record)
    boxRef.current?.focus()
    const waiting = readQueue(queueKey(openId))
    const working = activeRunOf(chat, openId) != null || chat.streamTurn != null || chat.pending != null || (openId != null && workingChats(chat, listed.data).has(openId))
    if (working || (waiting.items.length > 0 && !waiting.held)) return enqueue()
    const result = await chat.send(text)
    if (result.ok) return settleSent(record.key, { phase: 'sent', runId: result.runId ?? null })
    if (result.reason === 'busy') return enqueue()
    if (result.reason === 'gone') return
    settleSent(record.key, { phase: result.reason === 'refused' ? 'refused' : 'failed' })
    if (result.unsure) maybeSent.add(was)
    keepFailed(typed, was)
  }

  return (
    <aside
      role="dialog"
      aria-modal="false"
      aria-label={`Ask ${MASTER_CONTROL}`}
      data-ask-drawer
      className="glass-strong bg-[color:rgb(from_var(--color-panel)_r_g_b/1)]! fixed top-[54px] right-3 bottom-3 z-40 flex w-[min(420px,calc(100vw-96px))] flex-col overflow-hidden rounded-panel anim-slide-in"
    >
      <header className="flex items-center gap-2 border-b border-line px-4 py-3">
        <h2 className="min-w-0 flex-1 truncate text-[15px] font-semibold tracking-[-0.01em] text-fg">Ask {MASTER_CONTROL}</h2>
        <Kbd>Esc</Kbd>
        <button type="button" onClick={() => closeAsk()} aria-label="Close" className="flex size-7 items-center justify-center rounded-md text-fg-3 hover:bg-tint/10 hover:text-fg">
          <X className="size-4" aria-hidden />
        </button>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-3">
        <p data-testid="ask-context" className="text-[12.5px] leading-relaxed text-fg-2">
          {elsewhere ? `You are on ${page}. Your message is about ${subject}.` : item ? `You are on ${page}, looking at ${subject}.` : `You are on ${page}.`}
        </p>
        {pin.quote && (
          <figure data-testid="ask-quote" className="mt-2 rounded-card border border-line bg-tint/[0.03] px-2.5 py-2">
            <figcaption className="text-[11px] text-fg-3">Quoted with your message, from {pin.quote.from === NO_NAME ? 'an unnamed post' : `a post by ${pin.quote.from}`}:</figcaption>
            <blockquote className="mt-1 border-l-2 border-line pl-2 text-[12.5px] break-words text-fg-2">
              {pin.quote.lines.map((line, i) => (
                <p key={i}>{line}</p>
              ))}
            </blockquote>
          </figure>
        )}
        <div className="mt-2 flex flex-wrap gap-1.5">
          {QUESTIONS.map((q) => (
            <button
              key={q}
              type="button"
              onClick={() => fillDraft(q, here)}
              className="rounded-full border border-line-strong bg-tint/[0.03] px-2.5 py-1 text-[11.5px] text-fg-2 transition-colors duration-150 hover:border-accent/50 hover:text-fg"
            >
              {q}
            </button>
          ))}
        </div>
        {offered && offeredOn && (
          <div data-testid="ask-offer" className="mt-3 rounded-card border border-line bg-tint/[0.03] px-2.5 py-2">
            {!empty && (
              <p role="status" className="text-[12.5px] text-fg-2">
                Your message is about {subjectName(pin, [offeredOn])}. One message is about one thing.
              </p>
            )}
            <button type="button" onClick={() => startNew(here, offered)} className="mt-1.5 text-left text-[12px] text-fg-2 underline underline-offset-2 hover:text-fg">
              Start a new message about {subjectName(offeredOn, [pin])}
            </button>
            {/* Only a ready question is offered without an item of its own. Always there, so that it is announced. */}
            <p role="status" className="text-[11px] text-fg-3">
              {!offered.about && offered.text ? `It starts with “${offered.text}”.` : null}
            </p>
            {!empty && <p className="mt-1 text-[11px] text-fg-3">What you wrote will be set aside, not thrown away. You can put it back until you reload this page.</p>}
          </div>
        )}
        {kept.map((k) => (
          <div key={k.id} data-testid="ask-kept" className="mt-3 rounded-card border border-line bg-tint/[0.03] px-2.5 py-2">
            <p className="text-[12px] text-fg-3">
              {!k.failed ? 'Set aside' : maybeSent.has(k.about) ? 'This may already have been sent' : 'This did not go through'}, about {subjectName(k.about, [pin, ...kept.map((other) => other.about)])}:
            </p>
            <p className="mt-1 text-[12.5px] break-words whitespace-pre-wrap text-fg-2">{k.text}</p>
            {k.failed && maybeSent.has(k.about) && <p className="mt-1 text-[11px] text-unranked">Check the chat before you send it again.</p>}
            <button type="button" onClick={() => putBack(k.id)} className="mt-1.5 text-[12px] text-fg-2 underline underline-offset-2 hover:text-fg">
              Put it back
            </button>
          </div>
        ))}
        {sent && <Reply sent={sent} />}
      </div>

      <form
        className="border-t border-line px-4 py-3"
        onSubmit={(e) => {
          e.preventDefault()
          void submit()
        }}
      >
        {unconfigured && (
          <p role="alert" className="mb-2 text-[12px] text-unranked">
            {MASTER_CONTROL} is not set up on this computer, so nothing can be sent.
          </p>
        )}
        <textarea
          ref={boxRef}
          rows={5}
          value={draft}
          onChange={(e) => setDraft(e.target.value, here, (e.nativeEvent as InputEvent).inputType?.startsWith('history'))}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
              e.preventDefault()
              if (!e.repeat) void submit()
            }
          }}
          aria-label={`Your message to ${MASTER_CONTROL}`}
          placeholder="Type a message, or pick a question above"
          className="w-full resize-none rounded-card border border-line bg-tint/[0.03] px-2.5 py-2 text-[13px] text-fg placeholder:text-fg-4 focus:border-accent/60 focus:outline-none"
        />
        <GoesInto />
        <p className="text-[11px] text-fg-4">
          The page name, item title{pin.quote ? `${safeLink(pin.link) ? ', link' : ''}, the quote above and a line saying it is not your words` : ' and link'} are added to your message. Nothing else.
        </p>
        <div className="mt-2 flex items-center gap-2">
          <Link
            to="/chat"
            onClick={() => {
              const home = sent ? queuedIn(chat, sent) : undefined
              const waiting = home?.key.slice(QUEUE_PREFIX.length)
              const session = waiting ?? ((sent?.runId && chat.runs[sent.runId]?.sessionId) || sent?.sessionId)
              if (waiting === 'new') {
                if (chat.openId !== null) chat.newChat()
              } else if (session) chat.openChat(session)
              closeAsk({ restoreFocus: false })
            }}
            className="text-[12px] text-fg-3 underline underline-offset-2 hover:text-fg"
          >
            Open the full chat
          </Link>
          <button
            type="submit"
            disabled={!canSend}
            title="Send (Ctrl or ⌘ + Enter)"
            className="ml-auto flex h-8 items-center gap-1.5 rounded-md bg-accent px-3 text-[12.5px] font-medium text-on-accent transition-colors duration-150 hover:bg-accent-strong disabled:bg-tint/10 disabled:text-fg-4"
          >
            <Send className="size-3.5" aria-hidden />
            Send
          </button>
        </div>
      </form>
    </aside>
  )
}

/** Where the message waits, if it does: every chat's queue is read, since a new chat's queue moves to its id. */
function queuedIn(chat: ReturnType<typeof useChatState>, sent: AskSent) {
  if (!sent.queueId) return undefined
  // The chats this tab knows (a queue held only in memory is not listed by the storage), then every stored queue.
  const keys = new Set([sent.sessionId, chat.openId, null, ...Object.values(chat.runs).map((r) => r.sessionId)].map(queueKey))
  try {
    const storage = globalThis.localStorage
    for (let i = 0; storage && i < storage.length; i++) {
      const key = storage.key(i)
      if (key?.startsWith(QUEUE_PREFIX)) keys.add(key)
    }
  } catch {
    // only the chats this tab knows
  }
  for (const key of keys) {
    const queue = readQueue(key)
    const item = queue.items.find((m) => m.id === sent.queueId)
    if (item) return { key, queue, item }
  }
  return undefined
}

/** Which chat the next message goes into: the one open on the Master Control page. */
function GoesInto() {
  const chat = useChatState()
  const session = useChatSession(chat.runsSupported === false ? null : chat.openId)
  const title = session.data?.session.title
  const line = !chat.openId ? 'Goes into a new chat.' : title ? `Goes into the chat “${title}”.` : `Goes into the chat open on the ${MASTER_CONTROL} page.`
  return <p className="mt-1 truncate text-[11px] text-fg-3">{line}</p>
}

/** Where the last message stands, in one sentence, with the reply once there is one. */
function Reply({ sent }: { sent: AskSent }) {
  const chat = useChatState()
  // These re-render when a queue changes; `queuedIn` then looks through all of them.
  useQueue(queueKey(sent.sessionId))
  useQueue(queueKey(chat.openId))
  useQueueCount()
  const home = queuedIn(chat, sent)
  const queued = home?.item
  const run = sent.runId ? chat.runs[sent.runId] : undefined

  let status: string
  if (sent.phase === 'refused') status = `${MASTER_CONTROL} is not set up, so it was not sent.`
  else if (sent.phase === 'failed') status = `${MASTER_CONTROL} did not confirm it. Check the full chat before you send it again.`
  else if (queued?.sending) status = 'Sending…'
  else if (queued) {
    status = home!.queue.held
      ? 'In the queue, which is paused. Open the full chat to resume it.'
      : home!.key !== queueKey(chat.openId)
        ? 'In the queue. It goes out when you open that chat again.'
        : 'In the queue. It goes out when the current turn ends.'
  } else if (run) {
    status = isActiveStatus(run.status)
      ? run.status === 'waiting_for_approval'
        ? `${MASTER_CONTROL} is waiting for your approval. Open the full chat to answer.`
        : `${MASTER_CONTROL} is working on it…`
      : run.status === 'completed'
        ? `${MASTER_CONTROL} replied.`
        : 'That turn did not finish. Open the full chat to see why.'
  } else if (sent.phase === 'sending') status = chat.streamTurn ? `${MASTER_CONTROL} is working on it…` : 'Sending…'
  else if (sent.phase === 'sent') status = `${MASTER_CONTROL} replied. Open the full chat to read it.`
  else status = 'It is no longer in the queue.'

  return (
    <div data-testid="ask-reply" className="mt-3 border-t border-line pt-3">
      <p role="status" className="text-[12.5px] text-fg-2">
        {status}
      </p>
      {run?.reply && (
        <div className="mt-2 text-[13px] text-fg-2">
          <Markdown source={run.reply} />
        </div>
      )}
    </div>
  )
}
