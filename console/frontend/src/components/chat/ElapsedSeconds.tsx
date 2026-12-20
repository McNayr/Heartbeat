import { useEffect, useState } from 'react'

/** Whole seconds since `since` (epoch ms), ticking once a second while mounted. */
export function ElapsedSeconds({ since, testId, title }: { since: number; testId?: string; title?: string }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1_000)
    return () => clearInterval(timer)
  }, [])
  return (
    <span data-testid={testId} className="font-mono tabular-nums" title={title}>
      {Math.max(0, Math.floor((now - since) / 1_000))} s
    </span>
  )
}
