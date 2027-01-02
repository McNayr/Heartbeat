import { RetryButton } from '../page/RetryButton'
import { useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Loader2, type LucideIcon } from 'lucide-react'
import { cn } from '../../lib/cn'
import { MASTER_CONTROL } from '../../lib/names'
import { isApiError } from '../../api/queries'
import { RESTARTING, RETRIES, useRetries } from '../../lib/noAnswer'

interface EmptyStateProps {
  icon?: LucideIcon
  title: string
  detail?: ReactNode
  hint?: ReactNode
  tone?: 'neutral' | 'warn' | 'error'
  className?: string
  children?: ReactNode
}

/** Designed empty / unavailable state. Always data-driven, never lorem. */
export function EmptyState({ icon: Icon, title, detail, hint, tone = 'neutral', className, children }: EmptyStateProps) {
  return (
    <div
      role="status"
      className={cn(
        'glass flex max-w-[520px] flex-col items-start gap-2 rounded-panel px-5 py-4 anim-fade-up',
        tone === 'warn' && 'border-unranked/30',
        tone === 'error' && 'border-attention/40',
        className,
      )}
    >
      <div className="flex items-center gap-2">
        {Icon && (
          <Icon
            className={cn('size-4', tone === 'warn' && 'text-unranked', tone === 'error' && 'text-attention', tone === 'neutral' && 'text-fg-3')}
            aria-hidden
          />
        )}
        <h3 className="text-[13.5px] font-semibold text-fg">{title}</h3>
      </div>
      {detail && <p className="text-[12.5px] leading-relaxed text-fg-2">{detail}</p>}
      {hint && <div className="font-mono text-[11.5px] leading-relaxed text-fg-3">{hint}</div>}
      {children}
    </div>
  )
}

export function LoadingState({ label = 'Loading…', className }: { label?: string; className?: string }) {
  return (
    <div role="status" aria-live="polite" className={cn('flex items-center gap-2 text-[12.5px] text-fg-3', className)}>
      <Loader2 className="size-3.5 animate-spin" aria-hidden />
      {label}
    </div>
  )
}

// Relative on purpose: it is run from the Heartbeat folder, and the kit export rewrites absolute paths.
const START = 'scripts/console_up.sh'

/** Headlines for each `what` a caller passes; anything else reads "Could not read <what>." */
const HEADLINES: Record<string, string> = {
  'the board': 'Could not read the board.',
  usage: 'Could not read usage.',
  'the search': 'Could not search the vault.',
  'the portfolio': 'Could not read the projects.',
  project: 'Could not read this project.',
  'project context': 'Could not read the project notes.',
  'git history': 'Could not read the change history.',
  agents: 'Could not read the agents.',
  'agent detail': 'Could not read this agent.',
  'agent runs': 'Could not read the runs.',
  lanes: 'Could not read the lanes.',
  'tool calls': 'Could not read the tool calls.',
}

function CopyButton({ text, label }: { text: string; label: string }) {
  const [copied, setCopied] = useState<boolean | null>(null)
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
    } catch {
      setCopied(false)
    }
  }
  return (
    <>
      <button type="button" onClick={() => void copy()} className="mt-1 underline underline-offset-2 hover:text-fg">
        {copied ? 'Copied' : label}
      </button>
      {copied === false && <span className="ml-2">Could not copy. Select the text instead.</span>}
    </>
  )
}

/**
 * A failed read: what failed in plain words, the fix when the cause is known, Try again, and the raw message and any
 * command under Details. Try again repeats every failed read on screen, so callers pass no handler.
 */
export function ErrorState({ error, what, className }: { error: unknown; what: string; className?: string }) {
  const client = useQueryClient()
  const retries = useRetries(error)
  // `fetch` rejects with a TypeError when nothing answers.
  const offline = error instanceof TypeError
  const message = error instanceof Error ? error.message : String(error)
  // A missing or refused route gets no fix; only a server failure on the board does.
  const boardFailed = what === 'the board' && isApiError(error) && error.status >= 500
  const fix = offline
    ? `${RESTARTING} ${retries ? RETRIES : 'Check that the Console is running, then press Try again.'}`
    : boardFailed
      ? `Try again. If it keeps failing, tell ${MASTER_CONTROL}.`
      : undefined
  return (
    <EmptyState
      icon={AlertTriangle}
      tone="error"
      title={offline ? 'The Console did not answer.' : (HEADLINES[what] ?? `Could not read ${what}.`)}
      detail={fix}
      className={className}
    >
      <RetryButton onRetry={() => client.refetchQueries({ type: 'active', predicate: (query) => query.state.status === 'error' }, { cancelRefetch: false })} />
      <details className="w-full text-[11.5px] text-fg-3">
        <summary className="cursor-pointer">Details</summary>
        <pre className="mt-1 font-mono break-words whitespace-pre-wrap">{message}</pre>
        <CopyButton text={message} label="Copy message" />
        {offline && (
          <>
            <p className="mt-2">In your Heartbeat folder, run:</p>
            <pre className="font-mono break-words whitespace-pre-wrap">{START}</pre>
            <CopyButton text={START} label="Copy command" />
          </>
        )}
      </details>
    </EmptyState>
  )
}
