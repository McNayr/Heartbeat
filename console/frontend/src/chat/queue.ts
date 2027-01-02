/**
 * The orchestrator chat's message queue (pure logic): what the operator sends while a turn runs waits here and goes
 * out one message at a time. One queue per conversation, kept in localStorage `hb.chat.queue.<session id | new>`.
 */
export interface QueuedMessage {
  id: string
  text: string
  /** When it was queued (epoch ms). */
  at: number
  /** On its way: it stays stored until the server accepts it, and nothing else is sent meanwhile. */
  sending?: boolean
  /** It may have arrived: its send got no answer, or its sender went away first (a reload, a closed tab). */
  unsure?: boolean
}

export interface Queue {
  items: QueuedMessage[]
  /** Nothing goes out by itself until the operator resumes (a turn did not complete, or a send failed). */
  held: boolean
  /** The message he chose to "send now": the turn it interrupts must not hold the queue. */
  force: string | null
}

export const EMPTY_QUEUE: Queue = Object.freeze({ items: [], held: false, force: null }) as Queue

export const QUEUE_PREFIX = 'hb.chat.queue.'

/** `null`: a new chat, which has no session id until its first turn starts. */
export const queueKey = (sessionId: string | null): string => `${QUEUE_PREFIX}${sessionId ?? 'new'}`

/** An empty queue forgets its hold. */
const tidy = (q: Queue): Queue => (q.items.length === 0 ? EMPTY_QUEUE : q)

export function add(q: Queue, text: string, id: string, at: number): Queue {
  const t = text.trim()
  if (!t) return q
  return { ...q, items: [...q.items, { id, text: t, at }] }
}

/** An edit to nothing keeps the old words (removing is its own button). */
export function edit(q: Queue, id: string, text: string): Queue {
  const t = text.trim()
  if (!t) return q
  return { ...q, items: q.items.map((m) => (m.id === id ? { ...m, text: t } : m)) }
}

export function remove(q: Queue, id: string): Queue {
  return tidy({ ...q, items: q.items.filter((m) => m.id !== id), force: q.force === id ? null : q.force })
}

/** Moves a message up (`-1`) or down (`+1`); a move past either end changes nothing. */
export function move(q: Queue, id: string, delta: -1 | 1): Queue {
  const from = q.items.findIndex((m) => m.id === id)
  const to = from + delta
  if (from < 0 || to < 0 || to >= q.items.length) return q
  const items = [...q.items]
  ;[items[from], items[to]] = [items[to]!, items[from]!]
  return { ...q, items }
}

/** He decided what goes out: the "may have arrived" marks are spent. */
const sure = (items: QueuedMessage[]): QueuedMessage[] => items.map(({ unsure: _unsure, ...m }) => m)

/** "Send now": first in line, and the hold lifts. */
export function sendNow(q: Queue, id: string): Queue {
  const item = q.items.find((m) => m.id === id)
  if (!item) return q
  return { items: sure([item, ...q.items.filter((m) => m.id !== id)]), held: false, force: id }
}

/**
 * The message to send now (the first one) and the queue with it marked "sending"; nothing while held, empty, or while
 * another message is on its way. `remove` drops it once the server has it, `requeue` brings it back if not.
 */
export function startSending(q: Queue): { item: QueuedMessage | null; queue: Queue } {
  const [item, ...rest] = q.items
  if (!item || q.held || q.items.some((m) => m.sending)) return { item: null, queue: q }
  return { item, queue: { items: [{ ...item, sending: true }, ...rest], held: false, force: q.force === item.id ? null : q.force } }
}

/**
 * For the holder of the send lock: a message still "sending" lost its sender. It may or may not have arrived, so it
 * waits, held, for him to look and decide; sending it again by itself could send it twice.
 */
export function recover(q: Queue): Queue {
  if (!q.items.some((m) => m.sending)) return q
  return { ...q, held: true, items: q.items.map(({ sending, ...m }) => (sending ? { ...m, unsure: true } : m)) }
}

/** A message that did not go out returns to the front. */
export function requeue(q: Queue, item: QueuedMessage, held: boolean): Queue {
  return { ...q, items: [item, ...q.items.filter((m) => m.id !== item.id)], held: q.held || held }
}

/** A turn did not complete: hold what waits, unless he cut that turn short himself with "send now". */
export function hold(q: Queue): Queue {
  return q.held || q.force != null || q.items.length === 0 ? q : { ...q, held: true }
}

export const resume = (q: Queue): Queue => (q.held ? { ...q, items: sure(q.items), held: false } : q)

/** A new chat got its session id: its queue follows it. */
export function merge(into: Queue, from: Queue): Queue {
  if (from.items.length === 0) return into
  return { items: [...into.items, ...from.items], held: into.held || from.held, force: into.force ?? from.force }
}

export const serialize = (q: Queue): string => JSON.stringify(q)

/** What was stored, or an empty queue for nothing, garbage or another shape. */
export function parse(raw: string | null): Queue {
  if (!raw) return EMPTY_QUEUE
  try {
    const v = JSON.parse(raw) as Partial<Queue> | null
    const items = Array.isArray(v?.items)
      ? v.items.filter((m): m is QueuedMessage => typeof m?.id === 'string' && typeof m.text === 'string' && typeof m.at === 'number')
      : []
    return tidy({ items, held: v?.held === true, force: typeof v?.force === 'string' ? v.force : null })
  } catch {
    return EMPTY_QUEUE
  }
}
