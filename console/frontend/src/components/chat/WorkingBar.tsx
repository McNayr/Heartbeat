import { Square } from 'lucide-react'
import { cn } from '../../lib/cn'
import { MASTER_CONTROL } from '../../lib/names'
import { ElapsedSeconds } from './ElapsedSeconds'
import './working-bar.css'

export type WorkingPhase = 'idle' | 'working' | 'approval' | 'stopping'

const LABEL: Record<WorkingPhase, string> = {
  idle: 'Idle',
  working: 'Working',
  approval: 'Waiting for your approval',
  stopping: 'Stopping…',
}

/**
 * Whether the open chat is idle or working, above its messages: an indeterminate bar (nobody knows how long a turn
 * takes, so no percent), the seconds since the message went out and what the orchestrator does now, plus Stop.
 * Amber while it waits for an approval.
 */
export function WorkingBar({ phase, who, since, current, onStop }: { phase: WorkingPhase; who?: string | null; since: number | null; current: string | null; onStop?: () => void }) {
  const busy = phase !== 'idle'
  return (
    <div data-testid="chat-working-bar" data-state={phase} aria-label="Chat status" className="border-b border-line px-5 py-2">
      <div className="mx-auto flex max-w-[860px] items-center gap-3">
        <div className="min-w-0 flex-1">
          <p className={cn('flex min-w-0 items-center gap-1.5 text-[12px] leading-[18px]', phase === 'idle' ? 'text-fg-4' : phase === 'approval' ? 'text-unranked' : 'text-fg-2')}>
            <span data-testid="chat-working-label" className="shrink-0 font-medium">
              {phase === 'working' && who ? `${who} is working` : LABEL[phase]}
            </span>
            {busy && since != null && (
              <>
                <span aria-hidden>·</span>
                <ElapsedSeconds since={since} testId="chat-elapsed" title="Time since the message was sent" />
              </>
            )}
            {phase === 'working' && current && (
              <>
                <span aria-hidden>·</span>
                <span data-testid="chat-working-current" className="min-w-0 truncate" title={current}>
                  {current}
                </span>
              </>
            )}
          </p>
          <div aria-hidden className="relative mt-1 h-[3px] overflow-hidden rounded-full bg-tint/[0.06]">
            {phase === 'working' && <span data-testid="chat-working-motion" className="hb-bar-slide absolute inset-y-0 left-0 w-1/3 rounded-full bg-accent" />}
            {phase === 'stopping' && <span className="hb-bar-slide-slow absolute inset-y-0 left-0 w-1/3 rounded-full bg-fg-3" />}
            {phase === 'approval' && <span className="absolute inset-0 animate-pulse rounded-full bg-unranked/70" />}
          </div>
        </div>
        {onStop && busy && (
          <button
            type="button"
            onClick={onStop}
            disabled={phase === 'stopping'}
            title={`Stop this turn: ${MASTER_CONTROL} ends it at its next safe point`}
            className="flex h-7 shrink-0 items-center gap-1.5 rounded-md border border-line-strong bg-tint/5 px-2.5 text-[12px] text-fg-2 transition-colors duration-150 enabled:hover:border-attention/50 enabled:hover:text-fg disabled:opacity-50"
          >
            <Square className="size-3" aria-hidden />
            Stop
          </button>
        )}
      </div>
    </div>
  )
}
