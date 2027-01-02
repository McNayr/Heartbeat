import { useId, useState } from 'react'
import type { Lane, LaneResumeRequest } from '../../api/types'
import { cn } from '../../lib/cn'
import { herdrTone } from '../../lib/status'
import { absoluteTime } from '../../lib/time'
import { Chip } from '../ui/Chip'
import { RawDetail } from '../ui/NoAnswer'
import { hasAgent, laneStateText, laneTone, offersNewSession, plural, resumeLabel, savedAgo, spaceTitle, terminalLabel, type LaneOutcome } from './lanes'

function Count({ testId, n, one, title, className }: { testId: string; n: number; one: string; title: string; className?: string }) {
  if (n === 0) return null
  return (
    <span data-testid={testId} title={title} className={cn('font-mono text-[11px] whitespace-nowrap text-fg-3', className)}>
      {plural(n, one)}
    </span>
  )
}

/** One lane: state, name, space, terminals, checkpoint, counts and the Resume actions with their outcome. */
export function LaneRow({
  lane,
  pending = false,
  starting = false,
  outcome,
  onResume,
}: {
  lane: Lane
  pending?: boolean
  /** This row just started a Hermes: hold the buttons until herdr-app shows an agent (or the hold ends). */
  starting?: boolean
  outcome?: LaneOutcome
  onResume: (opts: LaneResumeRequest) => void
}) {
  const nameId = useId()
  const [open, setOpen] = useState(false)
  const tone = laneTone(lane.state)
  const cp = lane.checkpoint
  const blockers = cp?.blockers ?? []
  const action = lane.resume.action
  const showSlug = lane.kind !== 'main' && lane.lane !== lane.name
  const startingUp = starting && !pending && !hasAgent(lane)
  const busy = pending || startingUp

  return (
    <li data-testid="lane-row" data-lane={lane.lane} data-state={lane.state} className="rounded-md border border-transparent px-3 py-2 transition-colors duration-150 hover:border-line hover:bg-tint/[0.025]">
      <div className="flex items-start gap-3">
        <span data-testid="lane-state" title={laneStateText(lane.state)} className={cn('mt-[5px] size-2 shrink-0 rounded-full', lane.state === 'working' && 'anim-pulse')} style={{ background: tone.color }}>
          <span className="sr-only">{laneStateText(lane.state)}</span>
        </span>

        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span id={nameId} data-testid="lane-name" className="text-[13px] font-medium text-fg">
              {lane.name}
            </span>
            {showSlug && (
              <span data-testid="lane-slug" className="font-mono text-[11.5px] text-fg-3" title={lane.kind === 'side' ? `Side lane of ${lane.name}` : 'A lane of no Heartbeat project'}>
                {lane.lane}
              </span>
            )}
            {lane.priority != null && (
              <span data-testid="lane-priority" className="font-mono text-[10.5px] text-fg-4" title={`Portfolio priority ${lane.priority}`}>
                #{lane.priority}
              </span>
            )}
            <span
              data-testid="lane-space"
              title={spaceTitle(lane)}
              className={cn('rounded-[4px] border px-1.5 text-[11px] leading-[18px] whitespace-nowrap', lane.space ? 'border-line-strong bg-tint/5 text-fg-2' : 'border-dashed border-line text-fg-4')}
            >
              {lane.space ? (lane.space.tab ? `${lane.space.name} / ${lane.space.tab.name}` : lane.space.name) : 'no space'}
            </span>
            {lane.other_spaces.length > 0 && (
              <span data-testid="lane-other-spaces" className="font-mono text-[10.5px] text-fg-4" title={`Also matched: ${lane.other_spaces.map((s) => s.name).join(', ')}`}>
                +{lane.other_spaces.length}
              </span>
            )}
            {lane.terminals.map((t) => {
              const termTone = t.app && t.state && t.state in herdrTone ? herdrTone[t.state as keyof typeof herdrTone] : undefined
              return (
                <Chip key={t.address} data-testid="lane-terminal" tone={termTone} dot={termTone != null} pulse={t.state === 'working'} className="font-mono" title={`Tab ${t.tab ?? '?'}${t.name ? ` · ${t.name}` : ''}`}>
                  {terminalLabel(t)}
                </Chip>
              )
            })}
          </div>

          <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5">
            <span data-testid="lane-saved" className="font-mono text-[11px] whitespace-nowrap text-fg-4" title={cp ? `Checkpoint saved ${absoluteTime(cp.created_at)}\n${cp.path}` : 'hermes-bag has no checkpoint for this lane'}>
              {cp ? savedAgo(cp.age_hours) : 'no checkpoint'}
            </span>
            <Count testId="lane-blockers" n={blockers.length} one="blocker" title={blockers.join('\n')} className="text-unranked" />
            <Count testId="lane-cards" n={lane.cards.length} one="card" title={lane.cards.map((c) => `${c.title} (${c.status})`).join('\n')} />
            <Count testId="lane-jobs" n={lane.jobs.length} one="job" title={lane.jobs.map((j) => [j.name, j.runtime, j.mode, j.address].filter(Boolean).join(' · ')).join('\n')} />
          </div>

          {cp && (
            // The button inherits its text colour from this wrapper.
            <div className="mt-1 text-fg-2">
              <button
                type="button"
                data-testid="lane-next"
                aria-expanded={open}
                onClick={() => setOpen((o) => !o)}
                title={open ? 'Show less' : 'Show the whole next step'}
                // Never `block` with clamp-2: both set display, and `block` wins, which turns the clamp off.
                className={cn('w-full text-left text-[12px] leading-relaxed', open ? 'block' : 'clamp-2')}
              >
                {cp.next_step ?? <span className="text-fg-4">No next step in the checkpoint</span>}
              </button>
            </div>
          )}
          {cp && open && (
            <div className="mt-1.5 space-y-1 border-l border-line pl-2.5 text-[11.5px] leading-relaxed text-fg-3">
              {cp.active_task && <p data-testid="lane-active-task">Was working on: {cp.active_task}</p>}
              {blockers.length > 0 && (
                <ul data-testid="lane-blocker-list" className="list-disc space-y-0.5 pl-4 text-unranked/90">
                  {blockers.map((b, i) => (
                    <li key={i}>{b}</li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          {pending && (
            <span role="status" className="text-[11px] text-fg-3">
              Working…
            </span>
          )}
          {startingUp && (
            <span role="status" title="Herdr has not detected the new Hermes yet; the buttons come back once it shows up" className="text-[11px] text-fg-3">
              Hermes is starting…
            </span>
          )}
          {offersNewSession(lane) && (
            <span className="inline-flex text-fg-3">
              <button
                type="button"
                aria-describedby={nameId}
                disabled={busy}
                onClick={() => onResume({ new: true })}
                title={`Start another Hermes session in ${lane.space?.name ?? lane.name}, next to the running agent`}
                className="rounded-md border border-transparent px-1.5 py-0.5 text-[11px] transition-colors duration-150 enabled:hover:border-line-strong enabled:hover:bg-tint/5 disabled:cursor-not-allowed disabled:opacity-50"
              >
                New session
              </button>
            </span>
          )}
          <span title={lane.resume.hint} className={cn('inline-flex', action ? 'text-fg' : 'text-fg-4')}>
            <button
              type="button"
              aria-describedby={nameId}
              disabled={!action || busy}
              onClick={() => onResume({ new: false })}
              title={lane.resume.hint}
              className={cn(
                'rounded-md border px-2.5 py-1 text-[12px] font-medium transition-colors duration-150 disabled:cursor-not-allowed',
                action ? 'border-accent/50 bg-accent-soft enabled:hover:border-accent enabled:hover:bg-accent/25' : 'border-line bg-transparent',
                busy && 'opacity-50',
              )}
            >
              {resumeLabel(action)}
            </button>
          </span>
        </div>
      </div>
      {outcome && (
        <p
          data-testid="lane-result"
          data-ok={String(outcome.ok)}
          role={outcome.ok ? 'status' : 'alert'}
          title={outcome.detail ?? undefined}
          className={cn('mt-1 pl-5 text-[11.5px] leading-relaxed', outcome.ok ? 'text-active' : 'text-attention')}
        >
          {outcome.text}
        </p>
      )}
      {outcome?.raw && <RawDetail text={outcome.raw} className="mt-1 pl-5" />}
    </li>
  )
}
