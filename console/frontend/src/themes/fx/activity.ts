/**
 * Calls back when an agent's or a board task's state changes. It only watches what the app has already
 * fetched (the query cache): it makes no request of its own and changes nothing. The board is polled on
 * every view; agents are seen while a view that loads them is open.
 */
import { useEffect, useRef } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import type { AgentsResponse, BoardResponse } from '../../api/types'

/** One `id → state` entry per thing that has a state. */
export function states(key: unknown, data: unknown): Map<string, string> {
  const out = new Map<string, string>()
  if (key === 'board') {
    for (const t of (data as BoardResponse).tasks ?? []) out.set(`task:${t.board}:${t.id}`, t.status)
  } else {
    const a = data as AgentsResponse
    for (const x of a.herdr?.agents ?? []) out.set(`herdr:${x.id}`, x.state)
    for (const x of a.hermes?.sessions ?? []) out.set(`hermes:${x.id}`, String(x.active))
    for (const x of a.claude_code?.sessions ?? []) out.set(`claude:${x.id}`, String(x.running))
    for (const x of a.codex?.sessions ?? []) out.set(`codex:${x.id}`, String(x.running))
    for (const x of a.antigravity?.sessions ?? []) out.set(`agy:${x.id}`, String(x.active))
  }
  return out
}

/** herdr 'working', a task 'running'. */
const WORKING = new Set(['working', 'running'])
const LISTS = ['agents', 'board']

/**
 * Only herdr agents and board tasks say whether work is being done. A session's running/active flag means
 * no more than an open terminal or a recent message, so it counts for neither busy nor finished.
 */
const anyWorking = (list: Map<string, string>) =>
  [...list].some(([id, state]) => (id.startsWith('herdr:') || id.startsWith('task:')) && WORKING.has(state))

/** Whether this change of state is a job finishing. A blocked or failed one has not finished. */
export function finished(id: string, was: string, now: string): boolean {
  if (id.startsWith('task:')) return now === 'done' ? was !== 'done' : now === 'review' && was === 'running'
  return id.startsWith('herdr:') && WORKING.has(was) && (now === 'done' || now === 'idle')
}

export interface ActivityHandlers {
  onFinish?: () => void
  /** Called with whether anything is working, at the start and after every list update. */
  onBusy?: (busy: boolean) => void
}

export function useActivityPulse(onChange: () => void, handlers: ActivityHandlers = {}): void {
  const client = useQueryClient()
  const callback = useRef(onChange)
  const extra = useRef(handlers)
  useEffect(() => {
    callback.current = onChange
    extra.current = handlers
  })
  useEffect(() => {
    const seen = new Map<string, Map<string, string>>()
    const working = new Map<string, boolean>()
    const report = () => extra.current.onBusy?.([...working.values()].some(Boolean))
    for (const key of LISTS) {
      const data = client.getQueryData([key])
      if (data && client.getQueryState([key])?.status !== 'error') working.set(key, anyWorking(states(key, data)))
    }
    report()
    return client.getQueryCache().subscribe((event) => {
      const key = event.query.queryKey
      // Only the lists themselves: ['agents', source, id] is one agent's transcript.
      const name = key[0] as string
      if (key.length !== 1 || !LISTS.includes(name)) return
      if (event.type === 'removed') {
        working.delete(name)
        return report()
      }
      if (event.type !== 'updated') return
      // After a failed fetch the old list is no evidence that anything is still working.
      if (event.action.type === 'error') {
        working.set(name, false)
        return report()
      }
      if (event.action.type !== 'success') return
      const now = states(name, event.query.state.data)
      const before = seen.get(name)
      seen.set(name, now)
      working.set(name, anyWorking(now))
      report()
      // The first sight of a list, and things appearing or leaving, are not a change of state.
      if (!before) return
      const changed = [...now].filter(([id, state]) => before.has(id) && before.get(id) !== state)
      if (changed.length) callback.current()
      if (changed.some(([id, state]) => finished(id, before.get(id)!, state))) extra.current.onFinish?.()
    })
  }, [client])
}
