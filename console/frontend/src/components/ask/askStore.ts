/**
 * The ask drawer's state, kept outside React so any code can call `openAsk` and the draft survives closing the drawer.
 * It lives in memory only: a reload starts empty. See docs/ASK_DRAWER.md.
 */
import { useSyncExternalStore } from 'react'

/** The item a request is about: what he would call it, and its address inside the Console (`/work?pane=board&q=…`). */
export interface AskAbout {
  title: string
  link?: string
  /** Someone else's text that goes with the message, marked as a quote. It is never put in the box. */
  quote?: AskQuote
}

export interface AskQuote {
  /** Tells one record from another, so that words written about one are not sent with another's text. */
  id: string
  from: string
  /** Already masked by the server. `openAsk` makes each one a single line of limited length. */
  lines: string[]
}

/** A ready-written message needs the item it is about, so a `draft` cannot be given without `about`. */
export type AskRequest =
  | {
      about: AskAbout
      /** A ready-written message he can edit. It is never sent by itself. */
      draft?: string
    }
  | { about?: never; draft?: never }

/** The last message sent from the drawer, so its reply state can be shown. */
export interface AskSent {
  key: number
  text: string
  /** The chat it went into (null: a new chat). */
  sessionId: string | null
  /** Set when it joined the chat queue. */
  queueId: string | null
  /** The run that answers it, once the server has named one. Replies are matched by this id only. */
  runId: string | null
  phase: 'sending' | 'queued' | 'sent' | 'failed' | 'refused'
}

/** What words are about: an item, or only the page (its name) when no item was on screen. */
export type Subject = (AskAbout & { page?: never }) | { page: string; title?: never; link?: never; quote?: never }

/** `fromScreen`: taken from the page when he began the text, not named by `openAsk`. */
export type PinnedAbout = Subject & { at: string | null; fromScreen?: boolean }

/** A message kept beside the box, whole and with its own item, until he puts it back. */
export interface AskKept {
  id: number
  text: string
  about: PinnedAbout
  /** True when a send did not go through; otherwise it was set aside for another message. */
  failed: boolean
}

/** A new message the drawer offers while the box holds words about something else. */
export interface AskOffer {
  text: string
  /** The item `openAsk` named; null for one about whatever is on screen when he accepts. */
  about: PinnedAbout | null
}

interface AskState {
  open: boolean
  draft: string
  /** The last text the drawer itself put in the box: still untouched while `draft` equals it. */
  filled: string
  /** What the whole draft is about; `at` is where it was named (null until the drawer has seen it). */
  about: PinnedAbout | null
  offer: AskOffer | null
  kept: AskKept[]
  sent: AskSent | null
  /** Grows with each request to open, so the box takes the focus again. */
  focusTick: number
}

const EMPTY: AskState = { open: false, draft: '', filled: '', about: null, offer: null, kept: [], sent: null, focusTick: 0 }

let state = EMPTY
/** What had the focus when the drawer opened. */
let opener: HTMLElement | null = null
const listeners = new Set<() => void>()
/** What each recent text in the box was about, so that an undo brings the item back with the words. */
const seen = new Map<string, PinnedAbout>()
const SEEN_MAX = 500
let keptId = 0

function set(patch: Partial<AskState>): void {
  state = { ...state, ...patch }
  if (state.draft.trim() && state.about) {
    seen.delete(state.draft) // so the newest stays longest
    seen.set(state.draft, state.about)
    if (seen.size > SEEN_MAX) seen.delete(seen.keys().next().value!)
  }
  for (const listener of listeners) listener()
}

const subscribe = (listener: () => void) => {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

export const useAsk = (): AskState => useSyncExternalStore(subscribe, () => state)

/** Whether the box holds words of his own, which nothing may replace or throw away. */
const ownWords = (): boolean => state.draft.trim() !== '' && state.draft !== state.filled

/** Puts ready-written text in the box without losing anything he typed. Only for what the box is already about. */
function fill(text: string): Partial<AskState> {
  if (!ownWords()) return { draft: text, filled: text }
  return state.draft.includes(text) ? {} : { draft: `${state.draft.trimEnd()}\n\n${text}` }
}

const TITLE_MAX = 120
/** A title as it is written into a message: one short line that cannot close the quotes around it. */
export const quoted = (title: string): string => {
  const line = title.replace(/\s+/g, ' ').replace(/["“”]/g, "'").replace(/@/g, '\uFF20').trim()
  return `“${line.length > TITLE_MAX ? `${line.slice(0, TITLE_MAX - 1)}…` : line}”`
}

const QUOTE_LINE_MAX = 300
const QUOTE_LINES_MAX = 3
export const NAME_MAX = 80

/** In `from` of a quote whose record names nobody. */
export const NO_NAME = 'n/a'

/**
 * Someone else's text as one short line: it cannot start a line of its own or reorder the text around it. Every "@"
 * becomes the fullwidth one, because the gateway fetches or attaches what `@url:`, `@file:` or `@diff` name wherever
 * it stands in a message.
 */
export const quoteLine = (text: string, max = QUOTE_LINE_MAX): string => {
  const line = [...text.replace(/[\s\p{Cc}]+/gu, ' ').replace(/\p{Cf}/gu, '').replace(/@/g, '\uFF20').trim()]
  return line.length > max ? `${line.slice(0, max - 1).join('')}…` : line.join('')
}

const cleanQuote = ({ id, from, lines }: AskQuote): AskQuote => ({
  id,
  from: quoteLine(from, NAME_MAX),
  lines: lines.map((line) => quoteLine(line)).filter(Boolean).slice(0, QUOTE_LINES_MAX),
})

export const pageSubject = (page: string): string => (page === 'this page' ? page : `the ${page} page`)

/** An address inside the Console as the hash router writes it; anything else (another site) is dropped. */
export function safeLink(link: string | undefined): string | undefined {
  const path = link?.replace(/^#/, '')
  return path && path.startsWith('/') && !path.startsWith('//') && !/\s/.test(path) ? `#${path}` : undefined
}

export const sameItem = (a: Subject | null, b: Subject | null): boolean =>
  a?.title === b?.title && a?.page === b?.page && sameLink(a?.link, b?.link) && quoteId(a) === quoteId(b)

const quoteId = (on: Subject | null): string | undefined => (on?.page === undefined ? on?.quote?.id : undefined)

/** One item can be open on two pages (Map, Projects): links with a query are compared by it, others whole. */
function sameLink(a: string | undefined, b: string | undefined): boolean {
  const query = a?.split('?')[1]
  return query ? query === b?.split('?')[1] : a === b
}

/** Whether words pinned to `about` are about something other than what is on screen. */
export const otherThanScreen = (about: PinnedAbout, screen: PinnedAbout): boolean =>
  screen.title !== undefined ? !sameItem(about, screen) : about.at !== screen.at && about.page !== screen.page

export function openAsk({ about, draft }: AskRequest = {}): void {
  if (!state.open) opener = document.activeElement instanceof HTMLElement ? document.activeElement : null
  const show = { open: true, focusTick: state.focusTick + 1 }
  // A bare open keeps the draft and the item it was written for.
  if (!about) return set(show)
  const next: PinnedAbout = { ...about, ...(about.quote ? { quote: cleanQuote(about.quote) } : {}), at: null }
  // His words were written for something else: they stay as they are, and the new message is only offered.
  if (ownWords() && !sameItem(state.about, next)) return set({ ...show, offer: { text: draft ?? '', about: next } })
  // Untouched ready-written text belonged to the old item: it must not be sent about the new one.
  const stale = !draft && state.draft === state.filled && !sameItem(state.about, next)
  const text = draft ? fill(draft) : stale ? { draft: '', filled: '' } : {}
  set({ ...show, about: next, offer: null, ...text })
}

export function closeAsk({ restoreFocus = true }: { restoreFocus?: boolean } = {}): void {
  set({ open: false })
  if (restoreFocus && opener?.isConnected) opener.focus()
  opener = null
}

/**
 * His typing. What is on screen when he starts is pinned to the words; emptying the box lets such a pin go. `history`
 * marks an undo or redo: text that was in the box before takes back the item it had then.
 */
export function setDraft(draft: string, screen: PinnedAbout, history = false): void {
  const mayPin = !state.about || state.about.fromScreen
  if (!draft.trim()) return set({ draft, ...(mayPin ? { about: null } : {}), ...(state.offer?.about ? {} : { offer: null }) })
  const before = history ? seen.get(draft) : undefined
  if (before) return set({ draft, about: before })
  set({ draft, ...(!state.draft.trim() && mayPin ? { about: screen } : {}) })
}

/**
 * A ready question. In an empty or untouched box it starts over, so it is about what is on screen now. Over his words
 * about something else it is not added: a new message is offered instead.
 */
export function fillDraft(text: string, screen: PinnedAbout): void {
  const fresh = !ownWords()
  const about = state.about
  const focusTick = state.focusTick + 1
  if (!fresh && about && otherThanScreen(about, screen)) return set({ offer: { text, about: null }, focusTick })
  // A named item he has since left does not take a fresh question.
  const pin = fresh && (!about || about.fromScreen || about.at !== screen.at)
  set({ ...fill(text), ...(pin ? { about: screen } : {}), offer: null, focusTick })
}

/** The kept messages, with the words in the box added if they are his own. */
const withBoxKept = (): AskKept[] =>
  ownWords() && state.about ? [...state.kept, { id: ++keptId, text: state.draft, about: state.about, failed: false }] : state.kept

/** Takes up the offered message. His words are set aside, to be put back later. */
export function startNew(screen: PinnedAbout, { text, about }: AskOffer): void {
  // A request from `openAsk` that was not the one taken up stays on offer.
  const offer = !about && state.offer?.about ? state.offer : null
  set({ kept: withBoxKept(), draft: text, filled: text, about: about ?? screen, offer, focusTick: state.focusTick + 1 })
}

/** Whether an address already names the item a link points at. */
function names(address: string | null, link: string | undefined): boolean {
  if (!address || !link) return false
  const [path, query] = address.split('?')
  const [linkPath, linkQuery] = link.split('?')
  const has = new URLSearchParams(query)
  // Team leaves `pane` out on its first section, the office; a link always names it.
  if (path === '/team' && !has.has('pane')) has.set('pane', 'office')
  return path === linkPath && [...new URLSearchParams(linkQuery)].every(([key, value]) => has.get(key) === value)
}

/** Words begun before their item had loaded, at an address that already named it, move from the page to the item. */
export function pinScreen(screen: PinnedAbout): void {
  const about = state.about
  const loaded = about?.fromScreen && about.page !== undefined && screen.title !== undefined
  if (loaded && names(about.at, screen.link)) set({ about: screen })
}

/** Notes where a named item was named. It stays with the draft; with an empty box, leaving that address drops it. */
export function seeAddress(address: string): void {
  const about = state.about
  if (!about || about.at === address) return
  if (about.at === null) set({ about: { ...about, at: address } })
  else if (!state.draft.trim()) set({ about: null })
}

/** The message leaves the box, and its item goes with it. A message `openAsk` offered stays on offer. */
export const startSend = (sent: AskSent): void => set({ sent, draft: '', filled: '', about: null, offer: state.offer?.about ? state.offer : null })

/** A send did not go through: back into an unused box, or else kept as an entry of its own. */
export function keepFailed(text: string, about: PinnedAbout): void {
  if (!state.draft && !state.about) return set({ draft: text, about })
  set({ kept: [...state.kept, { id: ++keptId, text, about, failed: true }] })
}

/** Puts one kept message back in the box. Words of his that were there are set aside in its place. */
export function putBack(id: number): void {
  const entry = state.kept.find((k) => k.id === id)
  if (!entry) return
  const kept = withBoxKept().filter((k) => k.id !== id)
  set({ kept, draft: entry.text, filled: '', about: entry.about, focusTick: state.focusTick + 1 })
}

/** The queue sender says which run a queued message became. */
export function recordRun(queueId: string, runId: string): void {
  if (state.sent?.queueId === queueId) set({ sent: { ...state.sent, runId } })
}

/** Records how a send ended, unless a newer message has taken its place. */
export function settleSent(key: number, patch: Partial<AskSent>): void {
  if (state.sent?.key === key) set({ sent: { ...state.sent, ...patch } })
}

/** For tests. */
export function resetAsk(): void {
  opener = null
  seen.clear()
  set(EMPTY)
}
