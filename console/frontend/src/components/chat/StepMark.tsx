import { Check, CircleDashed, Loader2, X } from 'lucide-react'
import { cn } from '../../lib/cn'

const LABEL: Record<string, string> = { ok: 'Worked', error: 'Failed', running: 'Running', stopped: 'Did not finish' }

/**
 * A step's outcome: a check when it worked, a cross when it failed, a spinner while it runs. A step still marked
 * running after its turn ended never finished: a dashed circle, not a spinner that turns forever.
 */
export function StepMark({ status, live, className }: { status: string; live: boolean; className?: string }) {
  const shown = status === 'ok' || status === 'error' ? status : live ? 'running' : 'stopped'
  const Icon = shown === 'ok' ? Check : shown === 'error' ? X : shown === 'running' ? Loader2 : CircleDashed
  return (
    <span role="img" aria-label={LABEL[shown]} title={LABEL[shown]} data-mark={shown} className={cn('inline-flex shrink-0', className)}>
      <Icon
        aria-hidden
        className={cn(
          'size-3',
          shown === 'ok' && 'text-active',
          shown === 'error' && 'text-attention',
          shown === 'running' && 'animate-spin text-accent-strong',
          shown === 'stopped' && 'text-fg-4',
        )}
      />
    </span>
  )
}
