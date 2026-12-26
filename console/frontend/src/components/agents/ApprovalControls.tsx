import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ShieldAlert } from 'lucide-react'
import { useState } from 'react'
import { APPROVAL_CHOICES, APPROVAL_LABELS, postAgentApproval, type ApprovalChoice, type ApprovalOutcome } from '../../api/agentApproval'
import { qk } from '../../api/queries'
import type { HerdrAgent } from '../../api/types'
import { cn } from '../../lib/cn'

const ANSWERED: Record<ApprovalChoice, string> = {
  once: 'Approved once',
  session: 'Approved for this session',
  always: "Always allowed (added to Hermes' permanent allowlist)",
  deny: 'Denied',
}

/** Words of a status message that asks for an approval, for programs that report no `kind`. */
const ASKS_FOR_APPROVAL = /\b(approv|permission)/i

/** An hc terminal blocked on a permission prompt (a Hermes approval panel), which the Console can answer.
 *  Without a reported kind, the activity has to ask for an approval; approve.py still checks the screen. */
function waitsForApproval(agent: HerdrAgent): boolean {
  if (agent.state !== 'blocked' || agent.lifecycle === 'finished') return false
  if (agent.blocked_kind) return agent.blocked_kind === 'permission'
  return ASKS_FOR_APPROVAL.test(agent.activity ?? '')
}

interface Answer {
  choice: ApprovalChoice
  /** The prompt the answer was for (the row's activity then). */
  activity: string | null
  outcome?: ApprovalOutcome
  error?: string
}

function describe(answer: Answer): { ok: boolean; text: string } {
  if (answer.error != null) return { ok: false, text: `Could not reach the Console backend: ${answer.error}` }
  const { status, result } = answer.outcome!
  if (!result.ok) return { ok: false, text: result.error ?? `HTTP ${status}` }
  return { ok: true, text: [ANSWERED[answer.choice], result.key && `pressed ${result.key}`, result.state_after && `now ${result.state_after}`].filter(Boolean).join(' · ') }
}

/**
 * Under a Herdr row: the approval prompt the terminal waits on (its activity) with Hermes' four
 * answers, then what became of the answer. Posts POST /api/agents/{id}/approval with the prompt it
 * showed as `expect`, so a prompt that changed meanwhile is never answered; refreshes the agents
 * (and calls `onAnswered`, so a view built on other data, like the Office, refreshes too).
 */
export function ApprovalControls({ agent, onAnswered }: { agent: HerdrAgent; onAnswered?: () => void }) {
  const qc = useQueryClient()
  const [answer, setAnswer] = useState<Answer | null>(null)
  const activity = agent.activity ?? null
  const mutation = useMutation({
    mutationFn: (choice: ApprovalChoice) => postAgentApproval(agent.id, { choice, expect: activity ?? undefined }),
    onSuccess: (outcome, choice) => setAnswer({ choice, activity, outcome }),
    onError: (err, choice) => setAnswer({ choice, activity, error: err instanceof Error ? err.message : String(err) }),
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
          <div className="flex items-start gap-2">
            <ShieldAlert className="mt-0.5 size-3.5 shrink-0 text-attention" aria-hidden />
            <p className="min-w-0 flex-1 font-mono text-[11.5px] break-words whitespace-pre-wrap text-fg">{activity ?? 'Approval needed (the program sent no details)'}</p>
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            {APPROVAL_CHOICES.map((choice) => {
              const notOffered = offered != null && !offered.includes(choice)
              return (
                <button
                  key={choice}
                  type="button"
                  disabled={mutation.isPending || notOffered}
                  title={notOffered ? 'This prompt does not offer it' : undefined}
                  onClick={() => mutation.mutate(choice)}
                  className={cn(
                    'rounded-md border px-2 py-0.5 text-[11.5px] transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-40',
                    choice === 'deny' ? 'border-attention/50 text-attention hover:bg-attention/15' : 'border-line-strong bg-white/5 text-fg-2 hover:border-accent/50 hover:text-fg',
                  )}
                >
                  {APPROVAL_LABELS[choice]}
                </button>
              )
            })}
            {mutation.isPending && <span className="text-[11px] text-fg-3">Answering…</span>}
          </div>
        </div>
      )}
      {shown && (
        <p data-testid="approval-result" data-ok={String(shown.ok)} role={shown.ok ? 'status' : 'alert'} className={cn('px-1 text-[11.5px]', shown.ok ? 'text-active' : 'text-attention')}>
          {shown.text}
        </p>
      )}
    </div>
  )
}
