import type { ApprovalChoice } from '../../api/agentApproval'
import { parseExplain, type ApprovalLevel } from '../../api/approvalExplain'
import { cn } from '../../lib/cn'

const LEVEL: Record<ApprovalLevel, { word: string; tone: string }> = {
  routine: { word: 'Routine', tone: 'border-active/50 text-active' },
  careful: { word: 'Careful', tone: 'border-unranked/50 text-unranked' },
  dangerous: { word: 'Dangerous', tone: 'border-attention/50 text-attention' },
}

/** The only answers the backend accepts from the Console. */
export type Offered = Extract<ApprovalChoice, 'once' | 'deny'>
const isOffered = (choice: ApprovalChoice): choice is Offered => choice === 'once' || choice === 'deny'
const LABEL: Record<Offered, string> = { once: 'Allow this once', deny: 'Deny' }

const BUTTON = 'rounded-md border px-2 py-0.5 text-[11.5px] transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-40'
const TONE: Record<Offered, string> = {
  once: 'border-accent bg-accent-soft font-semibold text-fg',
  deny: 'border-attention/50 text-attention enabled:hover:bg-attention/15',
}

interface Props {
  /** As the backend sent it; anything incomplete reads as unknown. */
  explain: unknown
  /** The exact command (or the program's own prompt text); null = none sent. */
  command: string | null
  /** `command` is a one-line copy that may be cut short (a Herdr status message): show it open and say so. */
  shortened?: boolean
  /** The program's own short name for it, shown with the command. */
  detail?: string | null
  /** The choices the backend listed. */
  choices: readonly ApprovalChoice[]
  /** Listed choices this prompt turned out not to offer: greyed out. */
  unavailable?: readonly ApprovalChoice[]
  busy: boolean
  /** No answer may be sent now; the caller says why. */
  disabled?: boolean
  /** Answered already: the words and command stay, the buttons go. */
  answered?: boolean
  onChoose: (choice: Offered) => void
}

/**
 * The one place an approval is explained and answered: plain words first, then the command, always shown
 * open (a second step can hide in any form, such as `$(...)`, so none is guessed at). Only once and deny are ever offered,
 * whatever the server lists or says. Nothing is focused or preselected. Give it a `key` per prompt, so focus never
 * carries over to the next one.
 */
export function ApprovalPrompt({ explain: raw, command, shortened = false, detail, choices, unavailable = [], busy, disabled = false, answered = false, onChoose }: Props) {
  const explain = parseExplain(raw)
  const shown = choices.filter(isOffered)
  const available = shown.filter((c) => !unavailable.includes(c))
  const canApprove = available.includes('once')

  return (
    <div className="space-y-1.5 text-[12px] text-fg-2">
      {explain ? (
        <>
          <p data-testid="approval-level" data-level={explain.level} className={cn('inline-block rounded-md border px-1.5 text-[11px] font-semibold', LEVEL[explain.level].tone)}>
            Risk level: {LEVEL[explain.level].word}
          </p>
          <dl className="space-y-1">
            <div>
              <dt className="text-[11px] text-fg-3">What this kind of command does</dt>
              <dd className="text-[12.5px] font-medium text-fg">{explain.what}</dd>
            </div>
            <div>
              <dt className="text-[11px] text-fg-3">What can go wrong with this kind</dt>
              <dd className="text-fg">{explain.worst}</dd>
            </div>
          </dl>
          <p className="text-[11.5px] text-fg-3">This explains the first risk found. The command may do more.</p>
        </>
      ) : (
        <p className="text-[12.5px] font-medium text-fg">We can't explain this one. If you're not sure, choose Deny.</p>
      )}

      <details open>
        <summary className="cursor-pointer text-[11.5px] text-fg-3 hover:text-fg">Show the command</summary>
        {detail && <p className="mt-1 text-[11.5px] text-fg-3">{detail}</p>}
        {command ? (
          <>
            <code className="mt-1 block whitespace-pre-wrap break-all rounded-md border border-line bg-well/30 px-2 py-1 font-mono text-[11.5px] text-fg">{command}</code>
            {shortened && <p className="mt-1 text-[11.5px] text-attention">This is a shortened copy and the end may be missing. Check the terminal if you are not sure.</p>}
            <p className="mt-1 text-[11.5px] text-fg-3">Some secrets may be hidden, but not every one is recognised.</p>
          </>
        ) : (
          <p className="mt-1 text-[11.5px] text-fg-3">n/a (the program did not send it)</p>
        )}
      </details>

      {!answered && (
        <>
          <div className="flex flex-wrap items-center gap-1.5">
            {shown.map((choice) => {
              const gone = unavailable.includes(choice)
              return (
                <button
                  key={choice}
                  type="button"
                  disabled={disabled || busy || gone}
                  title={gone ? 'This prompt does not offer it' : undefined}
                  onClick={() => onChoose(choice)}
                  className={cn(BUTTON, TONE[choice])}
                >
                  {LABEL[choice]}
                </button>
              )
            })}
          </div>

          {explain && (
            <p data-testid="approval-no-always" className="text-[11.5px] text-fg-3">
              No “Always allow” here: the Console can't give lasting permission.
            </p>
          )}
          {!canApprove && (
            <p data-testid="approval-no-approve" className="text-[11.5px] text-attention">
              {choices.length === 0
                ? "This request offered no choices, so it can't be answered here."
                : `Still available: ${available.map((c) => LABEL[c]).join(', ') || 'nothing'}. There is no way to approve it here.`}
            </p>
          )}
        </>
      )}
    </div>
  )
}
