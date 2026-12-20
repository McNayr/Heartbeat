/**
 * Server-Sent Events subscription for `/api/events`.
 * `event: agents|board|portfolio|chat` → callback(name, payload) (`chat`: a chat run started, changed status or
 * ended; LiveProvider invalidates every `['chat', …]` query). Returns an
 * unsubscribe function. In fixture mode (or without EventSource) it is a no-op
 * and reports `supported: false` so the caller keeps polling.
 */
import { apiBase, usingFixtures } from './client'
import type { EventName, EventPayload } from './types'

export const EVENT_NAMES: EventName[] = ['agents', 'board', 'portfolio', 'chat']

export interface EventsHandle {
  supported: boolean
  close: () => void
}

export function subscribeEvents(
  onEvent: (name: EventName, payload: EventPayload | null) => void,
  onStatus?: (connected: boolean) => void,
): EventsHandle {
  if (usingFixtures() || typeof EventSource === 'undefined') {
    return { supported: false, close: () => {} }
  }
  const es = new EventSource(`${apiBase()}/api/events`)
  const listeners: Array<[EventName, (ev: MessageEvent) => void]> = []
  for (const name of EVENT_NAMES) {
    const fn = (ev: MessageEvent) => {
      let payload: EventPayload | null = null
      try {
        payload = ev.data ? (JSON.parse(ev.data) as EventPayload) : null
      } catch {
        payload = null
      }
      onEvent(name, payload)
    }
    es.addEventListener(name, fn as EventListener)
    listeners.push([name, fn])
  }
  es.onopen = () => onStatus?.(true)
  es.onerror = () => onStatus?.(false)
  return {
    supported: true,
    close: () => {
      for (const [name, fn] of listeners) es.removeEventListener(name, fn as EventListener)
      es.close()
    },
  }
}
