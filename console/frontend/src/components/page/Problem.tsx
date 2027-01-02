/** A source that could not be read: what failed in plain words, Try again, and the raw message under Details. */
import { useState } from 'react'
import { isApiError } from '../../api/queries'
import { NO_ANSWER, RESTARTING, RETRIES, useRetries } from '../../lib/noAnswer'
import { RetryButton } from './RetryButton'

// Relative on purpose: it is run from the Heartbeat folder, and the kit export rewrites absolute paths.
const START = 'scripts/console_up.sh'

export function Problem({ what, error, onRetry }: { what: string; error: unknown; onRetry: () => Promise<unknown> }) {
  const [copied, setCopied] = useState<boolean | null>(null)
  const retries = useRetries(error)
  // No HTTP status means nothing answered: that is the one cause known well enough to name a fix. A plain string is
  // what the Console itself answered.
  const offline = !isApiError(error) && typeof error !== 'string'
  const message = error instanceof Error ? error.message : String(error)
  const detail = offline ? `${message}\nIn your Heartbeat folder, run:\n${START}` : message
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(detail)
      setCopied(true)
    } catch {
      setCopied(false)
    }
  }
  return (
    <div role="alert" className="glass max-w-[520px] rounded-panel border-attention/40 px-4 py-3">
      <p className="text-[13.5px] font-semibold text-fg">{offline ? NO_ANSWER : what}</p>
      {offline && <p className="mt-0.5 text-[12.5px] text-fg-2">{`${RESTARTING} ${retries ? RETRIES : 'Check that the Console is running, then press Try again.'}`}</p>}
      <RetryButton onRetry={onRetry} />
      <details className="mt-2 text-[11.5px] text-fg-3">
        <summary className="cursor-pointer">Details</summary>
        <pre className="mt-1 font-mono break-words whitespace-pre-wrap">{detail}</pre>
        <button type="button" onClick={() => void copy()} className="mt-1 underline underline-offset-2 hover:text-fg">
          {copied ? 'Copied' : 'Copy'}
        </button>
        {copied === false && <span className="ml-2">Could not copy. Select the text instead.</span>}
      </details>
    </div>
  )
}
