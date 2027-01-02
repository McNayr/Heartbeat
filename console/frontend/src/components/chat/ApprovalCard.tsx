import { useState } from 'react'
import { ShieldAlert } from 'lucide-react'
import { ApiError } from '../../api/client'
import { answerChatApproval, type ChatApproval } from '../../api/chatStream'
import { MASTER_CONTROL } from '../../lib/names'
import { isNoAnswer, rawText, sendWords } from '../../lib/noAnswer'
import { ApprovalPrompt, type Offered } from '../approval/ApprovalPrompt'
import { RawDetail } from '../ui/NoAnswer'
import { ElapsedSeconds } from './ElapsedSeconds'

const OUTCOME: Record<Offered, string> = {
  once: 'Approved once',
  deny: 'Denied',
}

type CardState =
  | { phase: 'open' }
  | { phase: 'posting' }
  | { phase: 'failed'; message: string; raw?: string } // no confirmation that the answer got through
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
 * has waited, and the shared ApprovalPrompt with the choices it offers. An answer posts `POST /api/chat/approval`; the turn's
 * stream carries on either way (Hermes denies the command itself once `approvals.timeout` runs out). */
export function ApprovalCard({ approval, since }: { approval: ChatApproval; since: number }) {
  const [state, setState] = useState<CardState>({ phase: 'open' })

  const answer = async (choice: Offered) => {
    setState({ phase: 'posting' })
    try {
      await answerChatApproval(approval, choice)
      setState({ phase: 'settled', message: OUTCOME[choice] })
    } catch (e) {
      const gone = e instanceof ApiError && e.status === 409
      if (isNoAnswer(e)) setState({ phase: 'failed', message: sendWords('your answer'), raw: rawText(e) })
      else setState({ phase: gone ? 'settled' : 'failed', message: reason(e) })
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
            · waiting <ElapsedSeconds since={since} testId="approval-waiting" title={`Time since ${MASTER_CONTROL} asked`} />
            {approval.timeout_s != null && <> of {approval.timeout_s} s</>}
          </span>
        )}
      </div>
      <div className="mt-1.5">
        <ApprovalPrompt
          explain={approval.explain}
          command={approval.command || null}
          detail={approval.description || null}
          choices={approval.choices}
          busy={state.phase === 'posting'}
          answered={state.phase === 'settled'}
          onChoose={(choice) => void answer(choice)}
        />
      </div>
      {state.phase === 'settled' && (
        <p data-testid="approval-outcome" role="status" className="mt-1.5 font-medium text-fg">
          {state.message}
        </p>
      )}
      {state.phase === 'failed' && (
        <div role="alert" className="mt-1 text-[11.5px] text-attention">
          <p>{state.message}</p>
          {state.raw && <RawDetail text={state.raw} />}
        </div>
      )}
    </div>
  )
}
