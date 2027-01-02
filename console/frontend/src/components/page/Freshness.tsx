import { useEffect, useState } from 'react'
import { parseTs, zonedTime } from '../../lib/time'

/** A reading the browser received longer ago than this is old. */
export const OLD_AFTER_MS = 2 * 60_000
const TICK_MS = 15_000
/** Time a tab that was hidden has to refetch before its reading is called old. */
const SETTLE_MS = 30_000
/** How long the query cache keeps a reading after its page is left. */
const CACHE_MS = 5 * 60_000

interface AgeOptions {
  limit?: number
  /** The refetch is waiting for the network (offline). */
  paused?: boolean
  /** Give a tab that comes back into view time to refetch. Without it, age shows at once. */
  settle?: boolean
  /** Give a page just opened, showing a cached reading, that time too, unless it is over CACHE_MS past its limit. */
  arriving?: boolean
}

/**
 * Whether a reading is old, judged by when the browser `received` it (epoch ms; 0 or nothing: never). The clock is read
 * again every few seconds, so a reading grows old on screen even when a request hangs and nothing else changes.
 *
 * `old` is for the warning, which waits while a refetch has time to land. `aged` does not wait: use it before saying that
 * there is nothing.
 */
export function useReadingOld(received: number | undefined, { limit = OLD_AFTER_MS, paused = false, settle = true, arriving = false }: AgeOptions = {}) {
  const [clock, setClock] = useState(() => ({ now: Date.now(), shown: arriving ? Date.now() : 0, hidden: document.visibilityState === 'hidden' ? Date.now() : 0 }))
  useEffect(() => {
    // A hidden tab does not poll, so its clock stands still: nothing turns old behind the operator's back.
    const tick = () => {
      if (!settle || document.visibilityState !== 'hidden') setClock((c) => ({ ...c, now: Date.now() }))
    }
    const turn = () => {
      const at = Date.now()
      if (document.visibilityState === 'hidden') setClock((c) => ({ ...c, hidden: at }))
      else setClock((c) => ({ ...c, now: at, shown: at }))
    }
    const timer = setInterval(tick, TICK_MS)
    document.addEventListener('visibilitychange', turn)
    return () => {
      clearInterval(timer)
      document.removeEventListener('visibilitychange', turn)
    }
  }, [settle])
  // Only a reading still within its limit when the tab was hidden gets time to refetch: a warning does not go away.
  // A page just opened cannot know what it showed before, so with `arriving` a cached reading gets that time. A request
  // that hangs keeps a reading in the cache for hours, so one older than the cache would keep it does not.
  const withinReach = clock.hidden ? clock.hidden - (received ?? 0) <= limit : clock.shown - (received ?? 0) <= limit + CACHE_MS
  const settling = settle && clock.now - clock.shown < SETTLE_MS && withinReach
  const aged = paused || (!!received && clock.now - received > limit)
  const old = paused || (aged && !settling)
  return { old, aged }
}

export interface Source {
  name: string
  /** The server's read time of what is shown; null when it was never read. */
  at: string | null
  /** When the browser received it (epoch ms; 0: never). */
  received: number
  failed: boolean
}

/** One stamp for several sources: the oldest reading, and the names of those that failed. */
export function oldestReading(sources: Source[]) {
  const times = sources.flatMap((s) => {
    const t = parseTs(s.at)
    return t == null ? [] : [{ at: s.at, t }]
  })
  const receipts = sources.map((s) => s.received).filter((r) => r > 0)
  const failed = sources.filter((s) => s.failed).map((s) => s.name)
  return {
    at: times.sort((a, b) => a.t - b.t)[0]?.at ?? null,
    received: receipts.length ? Math.min(...receipts) : 0,
    failed: failed.length > 0,
    what: failed.length ? failed.join(', ') : undefined,
  }
}

interface Props extends AgeOptions {
  at: string | null
  failed?: boolean
  /** Names the reading when the page shows more than one. */
  what?: string
  /** Name it in the "old" wording too, not only after a failure. */
  nameWhenOld?: boolean
  /** When the browser received the data (epoch ms). Without it the reading's age is not judged. */
  received?: number
  /** For a caller that already judged the age. */
  old?: boolean
  /** Give the date even for a reading received today. */
  dated?: boolean
  /** Say nothing while the reading is fresh. */
  quiet?: boolean
  onRetry?: () => void
  retryLabel?: string
}

/**
 * When what is on screen was read. A failed refresh says so, and how old the reading is; so does a reading that has
 * grown old. A time from another day names its date (zonedTime).
 */
export function Freshness({ at, failed = false, what, nameWhenOld = false, received, limit, paused, settle, arriving, old, dated = false, quiet = false, onRetry, retryLabel = 'Try again' }: Props) {
  const age = useReadingOld(received, { limit, paused, settle, arriving })
  const isOld = old ?? age.old
  const time = zonedTime(at, { date: dated })
  if (!failed && !isOld) {
    return !quiet && time ? <p className="text-[11.5px] text-fg-4">Updated {time}.</p> : null
  }
  const line = (
    <>
      {failed ? `Could not refresh${what ? ` ${what}` : ''}.` : `This reading${nameWhenOld && what ? ` of ${what}` : ''} is old.`}
      {time && ` Showing the reading from ${time}.`}
    </>
  )
  if (!onRetry) {
    return (
      <p role="alert" className="text-[11.5px] text-attention">
        {line}
      </p>
    )
  }
  return (
    <div role="alert">
      <p className="text-[11.5px] text-attention">{line}</p>
      <button type="button" onClick={onRetry} className="mt-2 rounded-md border border-line-strong bg-tint/5 px-2.5 py-1 text-[12px] text-fg-2 hover:text-fg">
        {retryLabel}
      </button>
    </div>
  )
}
