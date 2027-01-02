/**
 * The unsent "Start a project" draft: localStorage, so it survives a page change and a reload, with a memory copy when
 * storage is missing or refuses a write.
 */
import { useMemo, useSyncExternalStore } from 'react'
import { MASTER_CONTROL } from '../../lib/names'

export const DRAFT_KEY = 'hb.start.draft'

export interface Draft {
  what: string
  whom: string
  done: string
  /** The message as he may have edited it; null until it is first written. */
  message: string | null
  /** The answers as they were written into a message, to tell his edits from ours. */
  built: string
  step: 'questions' | 'message'
}

export const EMPTY_DRAFT: Draft = { what: '', whom: '', done: '', message: null, built: '', step: 'questions' }

export function compose(d: Pick<Draft, 'what' | 'whom' | 'done'>): string {
  const answer = (text: string) => text.trim() || 'I have not decided yet.'
  return [
    `${MASTER_CONTROL}, I want to start a new project.`,
    `What it is:\n${answer(d.what)}`,
    `Who it is for:\n${answer(d.whom)}`,
    `How I will know it is done:\n${answer(d.done)}`,
    'Before any work starts, tell me your plan and ask me what you still need to know.',
  ].join('\n\n')
}

function parse(raw: string | null): Draft {
  if (!raw) return EMPTY_DRAFT
  try {
    const v = JSON.parse(raw) as Partial<Draft> | null
    const text = (x: unknown) => (typeof x === 'string' ? x : '')
    const message = typeof v?.message === 'string' ? v.message : null
    return {
      what: text(v?.what),
      whom: text(v?.whom),
      done: text(v?.done),
      message,
      built: text(v?.built),
      step: v?.step === 'message' && message !== null ? 'message' : 'questions',
    }
  } catch {
    return EMPTY_DRAFT
  }
}

let memory: string | null = null
const listeners = new Set<() => void>()

function read(): string | null {
  if (memory !== null) return memory
  try {
    return globalThis.localStorage?.getItem(DRAFT_KEY) ?? null
  } catch {
    return null
  }
}

export function saveDraft(next: Draft): void {
  const empty = !next.what && !next.whom && !next.done && next.message === null
  const raw = empty ? null : JSON.stringify(next)
  try {
    const storage = globalThis.localStorage
    if (!storage) throw new Error('no storage')
    if (raw === null) storage.removeItem(DRAFT_KEY)
    else storage.setItem(DRAFT_KEY, raw)
    memory = null
  } catch {
    memory = raw ?? ''
  }
  for (const listener of listeners) listener()
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  window.addEventListener('storage', listener) // another tab changed the draft
  return () => {
    listeners.delete(listener)
    window.removeEventListener('storage', listener)
  }
}

export function useDraft(): Draft {
  const raw = useSyncExternalStore(subscribe, read)
  return useMemo(() => parse(raw), [raw])
}
