/** Try again, which shows that it is working, and when it last tried if the problem is still there after it. */
import { useEffect, useRef, useState } from 'react'
import { zonedTime } from '../../lib/time'

/** Long enough to be seen when the answer comes at once. */
const SEEN_MS = 400

/** `onRetry` returns its promise, so that the button knows when the reading ended. */
export function RetryButton({ onRetry, label = 'Try again' }: { onRetry: () => Promise<unknown>; label?: string }) {
  const [trying, setTrying] = useState(false)
  const [tried, setTried] = useState<string | null>(null)
  const mounted = useRef(true)
  useEffect(() => {
    mounted.current = true
    return () => void (mounted.current = false)
  }, [])
  const press = async () => {
    if (trying) return
    setTrying(true)
    setTried(null)
    // A reading that fails is told by the page itself; here only its end counts.
    await Promise.allSettled([(async () => onRetry())(), new Promise((done) => setTimeout(done, SEEN_MS))])
    if (!mounted.current) return
    setTrying(false)
    setTried(new Date().toISOString())
  }
  return (
    <div className="mt-2 flex flex-wrap items-center gap-2">
      <button
        type="button"
        onClick={() => void press()}
        aria-disabled={trying}
        className="rounded-md border border-line-strong bg-tint/5 px-2.5 py-1 text-[12px] text-fg-2 hover:text-fg aria-disabled:opacity-60"
      >
        {trying ? 'Trying again…' : label}
      </button>
      {tried && <span className="text-[11.5px] text-fg-3">Last tried at {zonedTime(tried)}.</span>}
    </div>
  )
}
