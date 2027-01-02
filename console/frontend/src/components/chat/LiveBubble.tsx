import { Link } from 'react-router'
import { isActiveStatus } from '../../api/chatRuns'
import type { ChatStep } from '../../api/types'
import { MASTER_CONTROL } from '../../lib/names'
import { ApprovalCard } from './ApprovalCard'
import { activityHref, type LiveRun, type StreamTurn } from './chatState'
import { StepMark } from './StepMark'
import { formatDuration, plural, stepName } from './toolNames'

/** The live bubble keeps the newest steps only; Activity lists every one. */
export const BUBBLE_STEPS = 3

function Thinking() {
  return (
    <div className="flex items-center gap-1.5" data-testid="chat-thinking">
      <span className="size-1.5 rounded-full bg-accent anim-pulse" />
      <span className="size-1.5 rounded-full bg-accent anim-pulse [animation-delay:150ms]" />
      <span className="size-1.5 rounded-full bg-accent anim-pulse [animation-delay:300ms]" />
      Thinking…
    </div>
  )
}

function StepLine({ step, live }: { step: ChatStep; live: boolean }) {
  if (step.kind === 'note') {
    return (
      <li data-testid="chat-step" data-kind="note" className="truncate text-[11.5px] text-fg-4 italic" title={step.label}>
        {step.label}
      </li>
    )
  }
  const running = live && step.status === 'running'
  return (
    <li data-testid="chat-step" data-kind={step.kind} data-status={step.status} className="flex min-w-0 items-center gap-2 text-[11.5px]">
      <StepMark status={step.status} live={live} />
      <span className="shrink-0 text-fg-2">{stepName(step)}</span>
      {step.label && (
        <span className="min-w-0 flex-1 truncate font-mono text-[11px] text-fg-3" title={step.label}>
          {step.label}
        </span>
      )}
      {!running && step.duration_s != null && <span className="ml-auto shrink-0 font-mono text-[10.5px] text-fg-4 tabular-nums">{formatDuration(step.duration_s)}</span>}
    </li>
  )
}

/** A hub run in the conversation: its last 3 steps, a link to all of them on Activity, then its pending approval. */
export function LiveRunBubble({ run }: { run: LiveRun }) {
  const live = isActiveStatus(run.status)
  const shown = run.steps.slice(-BUBBLE_STEPS)
  const earlier = run.steps.length - shown.length
  return (
    <li className="flex justify-start" data-testid="chat-live" data-run={run.runId}>
      <div className="glass min-w-0 max-w-[78%] rounded-card px-3 py-2 text-[12px] text-fg-3">
        {shown.length === 0 ? (
          <Thinking />
        ) : (
          <ol aria-label="Latest steps" className="flex flex-col gap-1">
            {shown.map((s) => (
              <StepLine key={s.id} step={s} live={live} />
            ))}
          </ol>
        )}
        {run.steps.length > 0 && (
          <Link
            to={activityHref(run.sessionId, run.runId)}
            data-testid="chat-see-all"
            className="mt-1.5 inline-flex text-[11px] text-fg-3 underline decoration-line-strong underline-offset-2 transition-colors duration-150 hover:text-fg"
          >
            {earlier > 0 ? `${plural(earlier, 'earlier step')} · See all` : 'See all'}
          </Link>
        )}
        {run.approval && <ApprovalCard key={run.approval.request_id ?? run.approval.command} approval={run.approval} since={run.approvalSince ?? run.startedAt} />}
      </div>
    </li>
  )
}

/** A fallback turn (POST /api/chat/stream): its newest progress lines, approvals and the reply text so far. */
export function StreamBubble({ turn }: { turn: StreamTurn }) {
  const shown = turn.progress.slice(-BUBBLE_STEPS)
  const earlier = turn.progress.length - shown.length
  return (
    <li className="flex justify-start" data-testid="chat-live">
      <div className="glass min-w-0 max-w-[78%] rounded-card px-3 py-2 text-[12px] text-fg-3">
        {turn.progress.length === 0 && turn.approvals.length === 0 && !turn.text && <Thinking />}
        {shown.length > 0 && (
          <ol aria-label={`${MASTER_CONTROL} progress`} className="flex flex-col gap-0.5 font-mono text-[11px]">
            {shown.map((p) => (
              <li key={p.id} data-testid="chat-progress-line" className="flex min-w-0 gap-2">
                <span className="shrink-0 text-fg-2">{p.tool}</span>
                {p.preview && (
                  <span className="truncate" title={p.preview}>
                    {p.preview}
                  </span>
                )}
              </li>
            ))}
          </ol>
        )}
        {earlier > 0 && <p className="mt-1 text-[11px] text-fg-4">{plural(earlier, 'earlier step')}</p>}
        {turn.approvals.map((a) => (
          <ApprovalCard key={a.id} approval={a.approval} since={a.receivedAt} />
        ))}
        {turn.text && (
          <p data-testid="chat-live-text" className="mt-1.5 text-[13px] whitespace-pre-wrap text-fg-2">
            {turn.text}
          </p>
        )}
      </div>
    </li>
  )
}
