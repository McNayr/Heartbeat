import { onlineManager, useMutation, useQueryClient } from '@tanstack/react-query'
import { ShieldAlert } from 'lucide-react'
import { useState } from 'react'
import { APPROVAL_CHOICES, postAgentApproval, type ApprovalOutcome } from '../../api/agentApproval'
import { qk } from '../../api/queries'
import type { HerdrAgent } from '../../api/types'
import { cn } from '../../lib/cn'
import { isNoAnswer, rawText, sendWords } from '../../lib/noAnswer'
import { ApprovalPrompt, type Offered } from '../approval/ApprovalPrompt'
import { RawDetail } from '../ui/NoAnswer'

const ANSWERED: Record<Offered, string> = {
  once: 'Approved once',
  deny: 'Denied',
}

/** Words of a status message that asks for an approval, for programs that report no `kind`. */
const ASKS_FOR_APPROVAL = /\b(approv|permission)/i

/** An hc terminal blocked on a permission prompt (a Hermes approval panel), which the Console can answer.
 *  Without a reported kind, the activity has to ask for an approval; approve.py still checks the screen. */
export function waitsForApproval(agent: HerdrAgent): boolean {
  if (agent.state !== 'blocked' || agent.lifecycle === 'finished') return false
  if (agent.blocked_kind) return agent.blocked_kind === 'permission'
  return ASKS_FOR_APPROVAL.test(agent.activity ?? '')
}

/** An answer held until the connection is back would press a key later, unasked for by then: it is refused instead. */
const OFFLINE = 'Not sent: this browser is offline. Answer again once the connection is back.'

interface Answer {
  choice: Offered
  /** The prompt the answer was for (the row's activity then). */
  activity: string | null
  outcome?: ApprovalOutcome
  error?: string
  /** Nothing answered: the key may or may not have gone out. */
  lost?: boolean
}

function describe(answer: Answer): { ok: boolean; text: string; raw?: string } {
  if (answer.error === OFFLINE) return { ok: false, text: OFFLINE }
  if (answer.error != null) return answer.lost ? { ok: false, text: sendWords('your answer'), raw: answer.error } : { ok: false, text: answer.error }
  const { status, result } = answer.outcome!
  if (!result.ok) return { ok: false, text: result.error ?? `HTTP ${status}` }
  return { ok: true, text: [ANSWERED[answer.choice], result.key && `pressed ${result.key}`, result.state_after && `now ${result.state_after}`].filter(Boolean).join(' · ') }
}

/**
 * Under a Herdr row: the approval prompt the terminal waits on, explained and answered by the shared
 * ApprovalPrompt (its activity is a shortened copy of the command), then what became of the answer. Posts POST /api/agents/{id}/approval with the prompt it
 * showed as `expect`, so a prompt that changed meanwhile is never answered; refreshes the agents
 * (and calls `onAnswered`, so a view built on other data, like the Office, refreshes too).
 */
export function ApprovalControls({ agent, onAnswered, disabled = false }: { agent: HerdrAgent; onAnswered?: () => void; disabled?: boolean }) {
  const qc = useQueryClient()
  const [answer, setAnswer] = useState<Answer | null>(null)
  const activity = agent.activity ?? null
  const mutation = useMutation({
    // 'always': React Query must not hold the answer while offline and send it on reconnect.
    networkMode: 'always',
    mutationFn: (choice: Offered) => (onlineManager.isOnline() ? postAgentApproval(agent.id, { choice, expect: activity ?? undefined }) : Promise.reject(new Error(OFFLINE))),
    onSuccess: (outcome, choice) => setAnswer({ choice, activity, outcome }),
    onError: (err, choice) => setAnswer({ choice, activity, error: rawText(err), lost: isNoAnswer(err) }),
    onSettled: () => {
      onAnswered?.()
      return qc.invalidateQueries({ queryKey: qk.agents })
    },
  })

  const waiting = waitsForApproval(agent)
  const samePrompt = answer != null && answer.activity === activity
  // A new prompt replaces the last answer; until then, the answer stays (also once the row moved on).
  const shown = answer && (!waiting || samePrompt) ? describe(answer) : null
  const offered = samePrompt ? answer?.outcome?.result.offered ?? null : null
  if (!waiting && !shown) return null

  return (
    <div className="mx-3 mb-1.5 mt-0.5 space-y-1">
      {waiting && (
        <div role="group" aria-label={`Answer the approval in ${agent.name}`} data-testid="approval-bar" data-terminal={agent.id} className="rounded-md border border-attention/40 bg-attention/10 px-3 py-2 text-[12px] text-fg-2">
          <div className="mb-1 flex items-center gap-1.5 text-fg">
            <ShieldAlert className="size-3.5 shrink-0 text-attention" aria-hidden />
            <span className="font-semibold">Approval needed</span>
          </div>
          {/* Keyed by prompt: a new one starts unfocused. Prompts carry no id, so an
              identical one is only told apart when the row's status time moved (Office rows have none). */}
          <ApprovalPrompt
            key={`${agent.id}\n${activity}\n${agent.last_active_at ?? ''}`}
            explain={agent.explain}
            command={activity}
            // The status message: line breaks become spaces and it is cut at 200 characters.
            shortened
            // A row that lists no choices gets Hermes' four; approve.py checks the screen before pressing.
            choices={agent.choices ?? APPROVAL_CHOICES}
            unavailable={offered ? APPROVAL_CHOICES.filter((c) => !offered.includes(c)) : []}
            busy={mutation.isPending}
            disabled={disabled}
            onChoose={(choice) => mutation.mutate(choice)}
          />
          {mutation.isPending && <p className="mt-1 text-[11px] text-fg-3">Answering…</p>}
        </div>
      )}
      {shown && (
        <div data-testid="approval-result" data-ok={String(shown.ok)} role={shown.ok ? 'status' : 'alert'} className={cn('px-1 text-[11.5px]', shown.ok ? 'text-active' : 'text-attention')}>
          <p>{shown.text}</p>
          {shown.raw && <RawDetail text={shown.raw} />}
        </div>
      )}
    </div>
  )
}
