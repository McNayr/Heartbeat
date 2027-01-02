import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { subscribeEvents } from '../api/events'
import { usingFixtures } from '../api/client'
import { KEEP_READING } from '../api/queries'

export const POLL_INTERVAL_MS = 5_000
export const POLL_INTERVAL_LIVE_MS = 30_000

/** The Office (GET /api/office) joins the live agents and the dispatch jobs, so these events refresh it too. */
const OFFICE_EVENTS = new Set(['agents', 'board'])
const OFFICE_KEY = ['office'] as const

export interface LiveState {
  /** SSE stream currently open. */
  connected: boolean
  /** SSE attempted at all (false in fixture mode / no EventSource). */
  supported: boolean
  /** Effective polling interval for the data hooks. */
  pollInterval: number
  /** Fixture mode flag, surfaced in the status strip. */
  fixtures: boolean
  /** Last event received (for the status strip). */
  lastEventAt: number | null
}

const LiveContext = createContext<LiveState>({
  connected: false,
  supported: false,
  pollInterval: POLL_INTERVAL_MS,
  fixtures: false,
  lastEventAt: null,
})

export function LiveProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient()
  const [connected, setConnected] = useState(false)
  const [lastEventAt, setLastEventAt] = useState<number | null>(null)
  const supported = !usingFixtures() && typeof EventSource !== 'undefined'

  useEffect(() => {
    const handle = subscribeEvents(
      (name) => {
        setLastEventAt(Date.now())
        // What changed while a reading is on its way comes with the next event, or the next poll at the latest.
        // Not so for the chat: it has no poll, and its event comes only on a change.
        void qc.invalidateQueries({ queryKey: [name] }, name === 'chat' ? undefined : KEEP_READING)
        if (OFFICE_EVENTS.has(name)) void qc.invalidateQueries({ queryKey: OFFICE_KEY }, KEEP_READING)
      },
      (ok) => setConnected(ok),
    )
    return () => handle.close()
  }, [qc])

  const value = useMemo<LiveState>(
    () => ({
      connected,
      supported,
      pollInterval: connected ? POLL_INTERVAL_LIVE_MS : POLL_INTERVAL_MS,
      fixtures: usingFixtures(),
      lastEventAt,
    }),
    [connected, supported, lastEventAt],
  )

  return <LiveContext.Provider value={value}>{children}</LiveContext.Provider>
}

export function useLive(): LiveState {
  return useContext(LiveContext)
}
