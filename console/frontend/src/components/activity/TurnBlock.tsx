import { MessageSquare, ShieldAlert } from 'lucide-react'
import { cn } from '../../lib/cn'
import { MASTER_CONTROL } from '../../lib/names'
import { clockOf, plural } from '../chat/toolNames'
import type { ActivityTurn } from './activity'
import { StepRow } from './StepRow'

const ENDED: Record<string, string> = {
  cancelled: 'Stopped before it finished.',
  interrupted: 'Interrupted before it finished.',
  failed: 'This turn failed.',
  lost: 'The Console lost track of this turn.',
}

/** One turn: what the operator asked, then every step the orchestrator took for it, in order. */
export function TurnBlock({ turn, selected, onOpenChat }: { turn: ActivityTurn; selected: boolean; onOpenChat: () => void }) {
  const { run } = turn
  const ended = run && !turn.live ? ENDED[run.status] : undefined
  return (
    <article
      data-testid="activity-turn"
      data-run={run?.runId}
      data-live={turn.live || undefined}
      aria-label={`Turn: ${turn.user}`}
      className={cn('rounded-card border bg-panel/40 px-2 py-2', selected ? 'border-accent/40' : 'border-line')}
    >
      <header className="flex items-baseline gap-3 px-2 pb-1.5">
        <MessageSquare aria-hidden className="size-3 shrink-0 translate-y-[1px] text-fg-4" />
        <p data-testid="activity-turn-user" className="min-w-0 flex-1 truncate text-[13px] font-medium text-fg" title={turn.user}>
          {turn.user}
        </p>
        <span className="shrink-0 font-mono text-[10.5px] text-fg-4" title={turn.at != null ? new Date(turn.at * 1000).toLocaleString() : undefined}>
          {plural(turn.steps.length, 'step')}
          {turn.at != null && ` · ${clockOf(turn.at)}`}
        </span>
      </header>
      {turn.steps.length > 0 ? (
        <ol aria-label="Steps" className="space-y-px">
          {turn.steps.map((step, i) => (
            <StepRow key={`${step.id}-${i}`} step={step} live={turn.live} />
          ))}
        </ol>
      ) : (
        <p className="px-2 py-1 text-[12px] text-fg-4">{turn.live ? 'Starting…' : `No steps: ${MASTER_CONTROL} answered straight away.`}</p>
      )}
      {turn.live && run?.approval && (
        <div data-testid="activity-approval" className="mx-2 mt-1.5 flex items-center gap-2 rounded-md border border-unranked/40 bg-unranked/10 px-2.5 py-1.5 text-[12px] text-fg-2">
          <ShieldAlert aria-hidden className="size-3.5 shrink-0 text-unranked" />
          <span className="shrink-0 font-medium text-unranked">Waiting for your approval</span>
          <code className="min-w-0 flex-1 truncate font-mono text-[11px] text-fg-3" title={run.approval.command}>
            {run.approval.command}
          </code>
          <button type="button" onClick={onOpenChat} className="shrink-0 rounded-md border border-line-strong px-2 py-0.5 text-[11.5px] text-fg-2 hover:border-accent/50 hover:text-fg">
            Answer in Chat
          </button>
        </div>
      )}
      {ended && <p className={cn('px-2 pt-1.5 text-[11.5px]', run?.status === 'failed' || run?.status === 'lost' ? 'text-attention' : 'text-fg-3')}>{run?.status === 'failed' && run.error ? `This turn failed: ${run.error}` : ended}</p>}
    </article>
  )
}
