import { ChevronRight } from 'lucide-react'
import { useState } from 'react'
import type { ChatStep } from '../../api/types'
import { cn } from '../../lib/cn'
import { ElapsedSeconds } from '../chat/ElapsedSeconds'
import { StepMark } from '../chat/StepMark'
import { clockOf, formatDuration, stepName } from '../chat/toolNames'
import { readableResult } from './readableResult'

/**
 * One step on Activity: when it started, its plain name, its label (mono, cut to one line), how long it took and how
 * it ended. A click shows its result. A note (the orchestrator's own words between steps) is a muted line instead.
 */
export function StepRow({ step, live }: { step: ChatStep; live: boolean }) {
  const [open, setOpen] = useState(false)
  const time = clockOf(step.started_at)

  if (step.kind === 'note') {
    return (
      <li data-testid="activity-step" data-kind="note" data-status={step.status} className="flex gap-3 px-2 py-1">
        <span className="w-[56px] shrink-0 pt-px font-mono text-[10.5px] tabular-nums text-fg-4">{time}</span>
        <p className="min-w-0 flex-1 text-[12px] leading-relaxed whitespace-pre-wrap text-fg-3 italic">{step.label}</p>
      </li>
    )
  }

  const running = live && step.status === 'running'
  const result = readableResult(step.result)
  return (
    <li data-testid="activity-step" data-kind={step.kind} data-status={step.status} className={cn('rounded-md', open && 'bg-white/[0.03]')}>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        title={open ? 'Hide the result' : 'Show the result'}
        className="flex w-full min-w-0 items-center gap-3 rounded-md px-2 py-1 text-left transition-colors duration-150 hover:bg-white/[0.04]"
      >
        <span className="w-[56px] shrink-0 font-mono text-[10.5px] tabular-nums text-fg-4">{time}</span>
        <span className={cn('w-[96px] shrink-0 truncate text-[12px] font-medium', step.kind === 'subagent' ? 'text-review' : 'text-fg-2')}>{stepName(step)}</span>
        <span className="min-w-0 flex-1 truncate font-mono text-[11.5px] text-fg-3" title={step.label}>
          {step.label}
        </span>
        <span className="shrink-0 font-mono text-[10.5px] tabular-nums text-fg-4">
          {running && step.started_at != null ? <ElapsedSeconds since={step.started_at * 1000} title="Running for" /> : formatDuration(step.duration_s)}
        </span>
        <StepMark status={step.status} live={live} />
        <ChevronRight aria-hidden className={cn('size-3 shrink-0 text-fg-4 transition-transform duration-150', open && 'rotate-90')} />
      </button>
      {open && (
        <div data-testid="activity-result" className="mr-2 mb-2 ml-[80px] rounded-md border border-line bg-canvas/60 px-3 py-2">
          {result ? (
            <pre className="max-h-[320px] overflow-auto font-mono text-[11px] leading-relaxed break-words whitespace-pre-wrap text-fg-2">{result}</pre>
          ) : (
            <p className="text-[11.5px] text-fg-4">{running ? 'Still running: its result shows here when it ends.' : 'No result was recorded for this step.'}</p>
          )}
        </div>
      )}
    </li>
  )
}
