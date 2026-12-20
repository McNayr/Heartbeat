import { useState } from 'react'
import { ShieldAlert } from 'lucide-react'
import { ApiError } from '../../api/client'
import { answerChatApproval, type ApprovalChoice, type ChatApproval } from '../../api/chatStream'
import { cn } from '../../lib/cn'
import { ElapsedSeconds } from './ElapsedSeconds'

const LABEL: Record<ApprovalChoice, string> = {
  once: 'Approve once',
  session: 'Approve for this chat',
  always: 'Always allow',
  deny: 'Deny',
}

const OUTCOME: Record<ApprovalChoice, string> = {
  once: 'Approved once',
  session: 'Approved for this chat',
  always: "Always allowed (added to the orchestrator's allowlist)",
  deny: 'Denied',
}

type CardState =
  | { phase: 'open' }
  | { phase: 'posting' }
  | { phase: 'failed'; message: string } // the answer did not get through: try again
  | { phase: 'settled'; message: string } // answered here, or nothing is pending any more (409)

/** The backend's `{"error": "..."}` text when there is one, else the error message. */
function reason(e: unknown): string {
  if (e instanceof ApiError && e.body && typeof e.body === 'object' && 'error' in e.body) {
    const text = (e.body as { error: unknown }).error
    if (typeof text === 'string' && text) return text
  }
  return e instanceof Error ? e.message : String(e)
}

/** A pending orchestrator approval inside the live chat bubble: what Hermes wants to run, how long it
 * has waited, and one button per choice it offers. A click posts `POST /api/chat/approval`; the turn's
 * stream carries on either way (Hermes denies the command itself once `approvals.timeout` runs out). */
export function ApprovalCard({ approval, since }: { approval: ChatApproval; since: number }) {
  const [state, setState] = useState<CardState>({ phase: 'open' })

  const answer = async (choice: ApprovalChoice) => {
    setState({ phase: 'posting' })
    try {
      await answerChatApproval(approval, choice)
      setState({ phase: 'settled', message: OUTCOME[choice] })
    } catch (e) {
      const gone = e instanceof ApiError && e.status === 409
      setState({ phase: gone ? 'settled' : 'failed', message: reason(e) })
    }
  }

  return (
    <div
      role="group"
      aria-label="Approval needed"
      data-testid="chat-approval"
      className="mt-2 rounded-card border border-unranked/40 bg-unranked/10 px-3 py-2 text-[12px] text-fg-2"
    >
      <div className="flex flex-wrap items-center gap-1.5 text-fg">
        <ShieldAlert className="size-3.5 shrink-0 text-unranked" aria-hidden />
        <span className="font-semibold">Approval needed</span>
        {state.phase !== 'settled' && (
          <span className="text-fg-3">
            · waiting <ElapsedSeconds since={since} testId="approval-waiting" title="Time since the orchestrator asked" />
            {approval.timeout_s != null && <> of {approval.timeout_s} s</>}
          </span>
        )}
      </div>
      {approval.description && <p className="mt-1 text-fg-2">{approval.description}</p>}
      {approval.command && (
        <code className="mt-1 block whitespace-pre-wrap break-all rounded-md border border-line bg-black/30 px-2 py-1 font-mono text-[11.5px] text-fg">
          {approval.command}
        </code>
      )}
      {state.phase === 'settled' ? (
        <p data-testid="approval-outcome" role="status" className="mt-1.5 font-medium text-fg">
          {state.message}
        </p>
      ) : (
        <>
          <div className="mt-2 flex flex-wrap gap-1.5">
            {approval.choices.map((choice) => (
              <button
                key={choice}
                type="button"
                disabled={state.phase === 'posting'}
                onClick={() => void answer(choice)}
                title={choice === 'always' ? "Adds it to the orchestrator's allowlist" : undefined}
                className={cn(
                  'rounded-md border px-2 py-0.5 text-[11.5px] transition-colors duration-150 disabled:opacity-50',
                  choice === 'deny'
                    ? 'border-attention/40 text-fg-2 hover:bg-attention-soft hover:text-fg'
                    : choice === 'once'
                      ? 'border-accent/50 bg-accent-soft text-fg hover:border-accent'
                      : 'border-line-strong text-fg-2 hover:text-fg',
                )}
              >
                {LABEL[choice]}
              </button>
            ))}
          </div>
          {approval.choices.includes('always') && (
            <p className="mt-1 text-[10.5px] text-fg-4">Always allow adds it to the orchestrator's allowlist.</p>
          )}
          {state.phase === 'failed' && (
            <p role="alert" className="mt-1 text-[11.5px] text-attention">
              {state.message}
            </p>
          )}
        </>
      )}
    </div>
  )
}
