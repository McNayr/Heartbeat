/**
 * Where the chat queues live: localStorage, with a memory copy when it is missing or refuses a write. Every change
 * reads the stored queue first; sending also takes a lock all tabs share, so two never send the same message.
 */
import { useSyncExternalStore } from 'react'
import { EMPTY_QUEUE, parse, QUEUE_PREFIX, serialize, type Queue } from '../../chat/queue'

const memory = new Map<string, string>()
const listeners = new Set<() => void>()
/** Parsed queues by key, so a snapshot keeps its identity until the stored text changes. */
const cache = new Map<string, { raw: string | null; queue: Queue }>()

function readRaw(key: string): string | null {
  const kept = memory.get(key)
  if (kept !== undefined) return kept
  try {
    return globalThis.localStorage?.getItem(key) ?? null
  } catch {
    return null
  }
}

export function readQueue(key: string): Queue {
  const raw = readRaw(key)
  const hit = cache.get(key)
  if (hit && hit.raw === raw) return hit.queue
  const queue = parse(raw)
  cache.set(key, { raw, queue })
  return queue
}

const notify = () => {
  for (const listener of listeners) listener()
}

export function updateQueue(key: string, next: (q: Queue) => Queue): void {
  const before = readQueue(key)
  const after = next(before)
  if (after === before) return
  const raw = after.items.length ? serialize(after) : null
  try {
    const storage = globalThis.localStorage
    if (!storage) throw new Error('no storage')
    if (raw === null) storage.removeItem(key)
    else storage.setItem(key, raw)
    memory.delete(key)
  } catch {
    memory.set(key, raw ?? serialize(EMPTY_QUEUE))
  }
  notify()
}

/** Messages waiting in all chats. */
export function countQueued(): number {
  const keys = new Set(memory.keys())
  try {
    const storage = globalThis.localStorage
    for (let i = 0; storage && i < storage.length; i++) {
      const key = storage.key(i)
      if (key?.startsWith(QUEUE_PREFIX)) keys.add(key)
    }
  } catch {
    // only what is in memory
  }
  let total = 0
  for (const key of keys) total += readQueue(key).items.length
  return total
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  window.addEventListener('storage', listener) // another tab changed a queue
  return () => {
    listeners.delete(listener)
    window.removeEventListener('storage', listener)
  }
}

export const useQueue = (key: string): Queue => useSyncExternalStore(subscribe, () => readQueue(key))
export const useQueueCount = (): number => useSyncExternalStore(subscribe, countQueued)

/** The message being edited: it is not sent from under his cursor. */
let editing: string | null = null
export const editingId = (): string | null => editing
export function setEditing(id: string | null): void {
  if (editing === id) return
  editing = id
  notify()
}
export const useEditingId = (): string | null => useSyncExternalStore(subscribe, editingId)

/**
 * Voice holds the queue: he is being heard or his words are on their way to the chat, or her reply is due or being
 * said. Nothing queued may start a turn meanwhile. The session says when (`publishHold` in lib/voice/session.ts).
 */
let voice = false
export const voiceHolds = (): boolean => voice
export function setVoiceHold(held: boolean): void {
  if (voice === held) return
  voice = held
  notify()
}
export const useVoiceHold = (): boolean => useSyncExternalStore(subscribe, voiceHolds)

/**
 * Runs `task` while holding the queue's send lock, which all tabs of the Console share (Web Locks; a tab that closes
 * or reloads lets go). Without Web Locks it just runs: the stored "sending" mark still stops a second send.
 */
export async function withSendLock(key: string, task: () => Promise<void>): Promise<void> {
  const locks = globalThis.navigator?.locks
  if (!locks) {
    await task()
    return
  }
  await locks.request(key, task)
}

let seq = 0
export const newQueueId = (): string => `q-${Date.now().toString(36)}-${seq++}-${Math.random().toString(36).slice(2, 7)}`
