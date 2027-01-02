import { useQuery } from '@tanstack/react-query'
import { api } from '../../api/client'
import type { ChatSubject, LaneState } from '../../api/types'
import { cn } from '../../lib/cn'
import { isNoAnswer, rawText } from '../../lib/noAnswer'
import { NoAnswerLine, RawDetail } from '../ui/NoAnswer'
import { absoluteTime, relativeTime } from '../../lib/time'
import { POLL_INTERVAL_MS } from '../../state/live'
import { hasAgent, laneStateText, laneTone, resumeLabel, useLaneActions } from '../lanes/lanes'
import { Freshness } from '../page/Freshness'
import { Chip } from '../ui/Chip'
import { checkAgent, laneQueryKey } from './autoCheck'

/** The chip's words for a lane's state; the Lanes view's full sentence is its tooltip. */
const STATE_WORDS: Record<LaneState, string> = {
  blocked: 'waiting for you',
  error: 'stopped with an error',
  working: 'working',
  idle: 'idle',
  done: 'done',
  shell: 'no agent status',
  none: 'no terminals',
}

/**
 * F-CARD: the Hermes of the project the open chat is about, above its messages. It reads GET /api/lanes/{lane},
 * polled like the Lanes view: the state, the agent's latest status line and how long ago, and the lane's resume
 * button (Show jumps to its pane), which posts like a Lanes row. With no Hermes running it shows the checkpoint's next
 * step instead, and the button that starts one.
 */
export function SubjectCard({ subject }: { subject: ChatSubject }) {
  const query = useQuery({ queryKey: laneQueryKey(subject.lane), queryFn: () => api.lane(subject.lane), refetchInterval: POLL_INTERVAL_MS, retry: 1 })
  const { pending, outcomes, starting, run } = useLaneActions()
  const lane = query.data?.lane
  const key = subject.lane

  if (!lane) {
    return (
      <section aria-label={`${subject.name} in Herdr`} data-testid="chat-subject" data-lane={key} data-state="unknown" className="mx-auto max-w-[860px] rounded-card border border-line px-3.5 py-2.5 text-[12px] anim-fade-up">
        <span data-testid="chat-subject-name" className="text-[13px] font-medium text-fg">
          {subject.name}
        </span>
        {query.isError ? (
          <div role="alert" data-testid="chat-subject-error" className="mt-1 text-fg-3">
            {isNoAnswer(query.error) ? (
              <>
                <p>Could not read this lane.</p>
                <NoAnswerLine error={query.error} />
                <RawDetail text={rawText(query.error)} />
              </>
            ) : (
              <p>Could not read this lane: {rawText(query.error)}</p>
            )}
          </div>
        ) : (
          <p role="status" className="mt-1 text-fg-4">
            Reading its Herdr lane…
          </p>
        )}
      </section>
    )
  }

  const paused = query.fetchStatus === 'paused'
  // A failed or paused reading is not what is there now: it does not say that nothing runs or is saved.
  const notCurrent = query.isError || paused
  const agent = checkAgent(lane)
  const action = lane.resume.action
  const cp = lane.checkpoint
  const busyNow = pending[key] === true
  const startingUp = starting[key] === true && !busyNow && !hasAgent(lane)
  const busy = busyNow || startingUp
  const outcome = outcomes[key]

  return (
    <section aria-label={`${subject.name} in Herdr`} data-testid="chat-subject" data-lane={key} data-state={lane.state} className="mx-auto max-w-[860px] rounded-card border border-line bg-tint/[0.02] px-3.5 py-2.5 anim-fade-up">
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span data-testid="chat-subject-name" className="text-[13px] font-medium text-fg">
              {lane.name}
            </span>
            {agent ? (
              <>
                <Chip data-testid="chat-subject-state" tone={laneTone(lane.state)} pulse={lane.state === 'working'} title={laneStateText(lane.state)}>
                  {STATE_WORDS[lane.state] ?? lane.state}
                </Chip>
                <span data-testid="chat-subject-agent" className="font-mono text-[11px] text-fg-3" title={`The Hermes the auto check reads: terminal ${agent.address}, tab ${agent.tab ?? '?'}`}>
                  {agent.address} · {agent.app}
                </span>
              </>
            ) : (
              <span data-testid="chat-subject-no-hermes" className="text-[12px] text-fg-3">
                {notCurrent ? 'Hermes unknown' : 'No Hermes running'}
              </span>
            )}
          </div>
          {agent ? (
            <p className="mt-1 flex min-w-0 items-baseline gap-2 text-[12px] leading-relaxed">
              <span data-testid="chat-subject-activity" title={agent.activity ?? undefined} className={cn('min-w-0 truncate', agent.activity ? 'text-fg-2' : 'text-fg-4')}>
                {agent.activity ?? 'No status line from this Hermes yet'}
              </span>
              {agent.last_active_at && (
                <span data-testid="chat-subject-when" title={absoluteTime(agent.last_active_at)} className="shrink-0 font-mono text-[10.5px] text-fg-4">
                  {relativeTime(agent.last_active_at)}
                </span>
              )}
            </p>
          ) : (
            <p
              data-testid="chat-subject-next"
              title={[cp?.next_step, cp ? `Checkpoint saved ${absoluteTime(cp.created_at)}` : null].filter(Boolean).join('\n') || undefined}
              className="mt-1 clamp-2 text-[12px] leading-relaxed text-fg-2"
            >
              {cp ? (cp.next_step ? `Next step: ${cp.next_step}` : 'Its checkpoint names no next step.') : notCurrent ? 'Checkpoint unknown.' : 'No checkpoint saved for this lane.'}
            </p>
          )}
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          {busyNow && (
            <span role="status" className="text-[11px] text-fg-3">
              Working…
            </span>
          )}
          {startingUp && (
            <span role="status" title="Herdr has not detected the new Hermes yet; the button comes back once it shows up" className="text-[11px] text-fg-3">
              Hermes is starting…
            </span>
          )}
          <span title={lane.resume.hint} className={cn('inline-flex', action ? 'text-fg' : 'text-fg-4')}>
            <button
              type="button"
              disabled={!action || busy}
              onClick={() => void run(key, { new: false })}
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
      {notCurrent && <Freshness at={query.data?.generated_at ?? null} failed={query.isError} paused={paused} what="this lane" nameWhenOld quiet />}
      {outcome && (
        <p
          data-testid="chat-subject-result"
          data-ok={String(outcome.ok)}
          role={outcome.ok ? 'status' : 'alert'}
          title={outcome.detail ?? undefined}
          className={cn('mt-1 text-[11.5px] leading-relaxed', outcome.ok ? 'text-active' : 'text-attention')}
        >
          {outcome.text}
        </p>
      )}
      {outcome?.raw && <RawDetail text={outcome.raw} />}
    </section>
  )
}
