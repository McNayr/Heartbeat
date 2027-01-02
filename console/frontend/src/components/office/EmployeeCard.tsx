/**
 * The Office's side panels: the employee card (who they are, what they do now, the Chief of Staff's conversations,
 * their current job and its review, the scorecard, Resume, the message asking for a pause, and Fire), the approval panel a raised hand opens,
 * the vacancy panel, and the Fire confirmation dialog. Every text is for the CEO, in plain words.
 */
import { useEffect, useId, useMemo, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { Link } from 'react-router'
import { Pause, Play, UserX } from 'lucide-react'
import { useAgentDetail, usePortfolio } from '../../api/queries'
import type { FireRequest, HerdrAgent, Office, OfficeConversation, Scorecard, StaffMember, Vacancy } from '../../api/types'
import { cn } from '../../lib/cn'
import { MASTER_CONTROL } from '../../lib/names'
import { absoluteTime, relativeTime } from '../../lib/time'
import { openAsk } from '../ask/askStore'
import { ApprovalControls, waitsForApproval } from '../agents/ApprovalControls'
import { RawDetail } from '../ui/NoAnswer'
import { KeyValue, Section, SidePanel, type KeyValueRow } from '../ui/SidePanel'
import {
  TIER_LABEL,
  approvalAgent,
  chiefOfStaff,
  firstName,
  formatDay,
  formatMinutes,
  formatRate,
  hasEnded,
  isHisToReview,
  jobStateText,
  modeLabel,
  modelLabel,
  paneStateText,
  reviewLine,
  reviewText,
  reviewsUnread,
  roomColour,
  runtimeLabel,
  seatHolderLabel,
  shownActivity,
  staffWords,
  statusColor,
  waitingFor,
  waitingLine,
  type OfficeActionKind,
  type OfficeOutcome,
} from './office'
import { ReportViewer } from './ReportViewer'
import { ShowInHerdrButton } from './ShowInHerdr'

const when = (iso: string | null | undefined) => (iso ? `${absoluteTime(iso)} (${relativeTime(iso)})` : '—')

const sentence = (words: string) => words.charAt(0).toUpperCase() + words.slice(1)

function StatusChip({ staff, unread }: { staff: StaffMember; unread: boolean }) {
  const { status } = staff
  return (
    <span data-testid="employee-status" className="inline-flex h-[20px] items-center gap-1.5 rounded-full border border-line-strong bg-tint/5 px-2 text-[11px] font-medium whitespace-nowrap text-fg-2">
      <span aria-hidden className={cn('size-1.5 rounded-full', status === 'working' && 'anim-pulse')} style={{ background: statusColor(status) }} />
      {sentence(staffWords(staff, unread))}
    </span>
  )
}

function OutcomeLine({ outcome }: { outcome: OfficeOutcome }) {
  return (
    <>
      <p
        data-testid="office-outcome"
        data-ok={String(outcome.ok)}
        role={outcome.ok ? 'status' : 'alert'}
        className={cn('mx-4 my-3 rounded-md border px-3 py-2 text-[12.5px] leading-relaxed', outcome.ok ? 'border-active/30 bg-active/10 text-active' : 'border-attention/40 bg-attention/10 text-attention')}
      >
        {outcome.text}
      </p>
      {outcome.raw && <RawDetail text={outcome.raw} className="mx-4 mb-3" />}
    </>
  )
}

function ActionButton({ children, onClick, disabled, tone = 'normal', className }: { children: ReactNode; onClick?: () => void; disabled?: boolean; tone?: 'normal' | 'primary' | 'danger'; className?: string }) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className={cn(
        'inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-[12px] font-medium transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-45',
        tone === 'primary' && 'border-accent/50 bg-accent-soft text-fg enabled:hover:border-accent enabled:hover:bg-accent/25',
        tone === 'danger' && 'border-attention/50 text-attention enabled:hover:bg-attention/15',
        tone === 'normal' && 'border-line-strong bg-tint/5 text-fg-2 enabled:hover:border-accent/50 enabled:hover:text-fg',
        className,
      )}
    >
      {children}
    </button>
  )
}

/** Whether the answer card is up for this person. It shows the command, so nothing above it repeats it. */
function cardShowing(staff: StaffMember): boolean {
  const live = approvalAgent(staff)
  return live != null && waitsForApproval(live)
}

/** The prompt a blocked person waits on, with the Agents view's answers when the Console can give one. */
function ApprovalBlock({ staff, asked, onAnswered, actionsOff }: { staff: StaffMember; asked: StaffMember; onAnswered: () => void; actionsOff: boolean }) {
  const a = staff.approval ?? asked.approval
  const live = approvalAgent(staff)
  const earlier = approvalAgent(asked)
  // Kept mounted after the prompt went away, so the answer it got stays on screen.
  const agent: HerdrAgent | null = live ?? (earlier ? { ...earlier, state: 'idle', blocked_kind: null } : null)
  const stillWaiting = staff.status === 'blocked'
  const answering = cardShowing(staff)
  return (
    <Section title="What they are waiting for">
      <div className="space-y-2" data-testid="approval-details">
        <p className="text-[13px] text-fg">{stillWaiting ? waitingFor(staff) : `${firstName(staff.name)} is not waiting for you any more.`}</p>
        {!answering && a?.description && <p className="text-[12.5px] leading-relaxed text-fg-2">{a.description}</p>}
        {stillWaiting && a?.escalation && (
          <p data-testid="approval-escalation" className="text-[12.5px] leading-relaxed text-fg-2">
            Left for you because: {a.escalation}
          </p>
        )}
        {!a && staff.activity && <p className="text-[12.5px] leading-relaxed text-fg-2">{staff.activity}</p>}
        {!answering && a?.command && (
          <div>
            <p className="mb-1 text-[11.5px] text-fg-3">The command they want to run:</p>
            <pre data-testid="approval-command" className="overflow-x-auto rounded-md border border-line bg-well/40 p-2.5 font-mono text-[12px] whitespace-pre-wrap break-words text-fg">
              <code>{a.command}</code>
            </pre>
          </div>
        )}
        {(a?.kind === 'question' || a?.kind === 'auth') && stillWaiting && (
          <p className="text-[12px] leading-relaxed text-fg-3">
            The Console cannot answer this one for you. Answer it in their terminal. On Team, under Sessions, the Herdr tab lists it as {a.terminal}.
          </p>
        )}
      </div>
      {agent && (
        <div className="-mx-3 mt-2">
          <ApprovalControls agent={agent} onAnswered={onAnswered} disabled={actionsOff} />
        </div>
      )}
    </Section>
  )
}

/** The job's live terminal, through the Agents view's detail query. */
function LiveScreen({ agentId }: { agentId: string }) {
  const detail = useAgentDetail('herdr', agentId)
  const lines = detail.data && 'last_output' in detail.data ? (detail.data.last_output ?? []) : []
  return (
    <div className="mt-3" data-testid="live-screen">
      <p className="mb-1 text-[11.5px] text-fg-3">Their screen right now</p>
      {detail.isLoading && <p className="text-[12px] text-fg-4">Reading their screen…</p>}
      {detail.isError && <p className="text-[12px] text-fg-4">Their screen could not be read right now.</p>}
      {detail.data &&
        (lines.length ? (
          <pre className="max-h-40 overflow-auto rounded-md border border-line bg-well/40 p-2.5 font-mono text-[11.5px] whitespace-pre-wrap text-fg-2">{lines.join('\n')}</pre>
        ) : (
          <p className="text-[12px] text-fg-4">Nothing on their screen yet.</p>
        ))}
    </div>
  )
}

function ReviewActions({ staff, unread, pending, onReview }: { staff: StaffMember; unread: boolean; pending?: OfficeActionKind; onReview: (verdict: 'accept' | 'rework', note?: string) => Promise<OfficeOutcome> }) {
  const [anyway, setAnyway] = useState(false)
  const [reworkOpen, setReworkOpen] = useState(false)
  const [note, setNote] = useState('')
  const noteId = useId()
  const groupRef = useRef<HTMLDivElement>(null)
  // The control that opened the buttons is gone: keep the keyboard on them (on the group, not on Accept).
  useEffect(() => {
    if (anyway) groupRef.current?.focus()
  }, [anyway])
  const job = staff.job
  if (!job) return null
  const his = isHisToReview(job)
  if (!his && !hasEnded(job)) return null
  const line = his ? null : (
    <p data-testid="review-line" className="mt-3 text-[12.5px] leading-relaxed text-fg-2">
      {reviewLine(job, staff.name, unread)}
    </p>
  )
  if (!his && !anyway) {
    return (
      <>
        {line}
        <button type="button" onClick={() => setAnyway(true)} className="mt-1 text-[11.5px] text-fg-3 underline underline-offset-2 transition-colors duration-150 hover:text-fg">
          Give my verdict anyway
        </button>
      </>
    )
  }
  const busy = pending != null
  // On a job that is not his, Accept is recorded but moves nothing: say so before he clicks.
  const reviewer = job.waiting_on && job.stage === 'awaiting_avery' ? MASTER_CONTROL : job.stage === 'awaiting_lead' ? job.waiting_on : null
  // With the ledger unread the backend may refuse either verdict: promise nothing about what a click does.
  const ask = unread
    ? 'Some company records could not be read, so your verdict may be refused until they are repaired.'
    : his
      ? job.state === 'done'
        ? 'This one is yours to decide: accept the result or send it back.'
        : 'This one is yours to decide. You can send it back to be done again.'
      : job.state !== 'done'
        ? `${job.state === 'unknown' ? 'How the job ended is unknown' : 'The job stopped with a problem'}. You can send it back to be done again.`
        : reviewer
          ? `Accept is only noted: ${reviewer} still has to finish the review. Send back returns it now.`
          : 'Accept is only noted; it does not close the job.'
  const sendBack = async () => {
    const outcome = await onReview('rework', note)
    if (outcome.ok) {
      setReworkOpen(false)
      setNote('')
    }
  }
  const verdict = (
    <div ref={groupRef} tabIndex={-1} role="group" aria-label="Your verdict on this job" className="mt-3 rounded-md border border-line bg-tint/[0.02] p-3">
      <p className="mb-2 text-[12px] text-fg-2">{ask}</p>
      {reworkOpen ? (
        <form
          className="space-y-2"
          onSubmit={(e) => {
            e.preventDefault()
            void sendBack()
          }}
        >
          <label htmlFor={noteId} className="block text-[11.5px] text-fg-3">
            What should they fix? (optional)
          </label>
          <textarea
            id={noteId}
            rows={2}
            maxLength={500}
            value={note}
            onChange={(e) => setNote(e.target.value)}
            className="w-full resize-y rounded-md border border-line-strong bg-well/30 px-2.5 py-1.5 text-[12.5px] text-fg placeholder:text-fg-4 focus:border-accent/60 focus:outline-none"
            placeholder="For example: also cover the error case"
          />
          <div className="flex flex-wrap items-center gap-2">
            <button type="submit" disabled={busy} className="rounded-md border border-unranked/50 bg-unranked/10 px-2.5 py-1 text-[12px] font-medium text-unranked transition-colors duration-150 enabled:hover:bg-unranked/20 disabled:cursor-not-allowed disabled:opacity-45">
              Send back for rework
            </button>
            <ActionButton onClick={() => setReworkOpen(false)} disabled={busy}>
              Cancel
            </ActionButton>
            {pending === 'rework' && <span className="text-[11.5px] text-fg-3">Sending…</span>}
          </div>
        </form>
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          {job.state === 'done' && (
            <ActionButton tone="primary" disabled={busy} onClick={() => void onReview('accept')}>
              Accept the result
            </ActionButton>
          )}
          <ActionButton disabled={busy} onClick={() => setReworkOpen(true)}>
            Send back for rework
          </ActionButton>
          {pending === 'accept' && <span className="text-[11.5px] text-fg-3">Saving…</span>}
        </div>
      )}
    </div>
  )
  return (
    <>
      {line}
      {verdict}
    </>
  )
}

function ConversationRow({ c, office, projectName, actionsOff }: { c: OfficeConversation; office: Office; projectName: (slug: string) => string; actionsOff: boolean }) {
  const room = c.room ? office.rooms.find((r) => r.id === c.room) : undefined
  const where = c.kind === 'chat' ? 'Here in the Console' : room ? [room.name, c.project ? projectName(c.project) : null].filter(Boolean).join(' · ') : 'Not linked to a project'
  return (
    <li data-testid="conversation" data-kind={c.kind} className="rounded-md border border-line bg-tint/[0.02] px-3 py-2">
      <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
        <span className="text-[12.5px] font-medium text-fg">{c.label}</span>
        <span className="inline-flex items-center gap-1.5 text-[11.5px] text-fg-2">
          <span aria-hidden className={cn('size-1.5 rounded-full', c.state === 'working' && 'anim-pulse')} style={{ background: statusColor(c.state === 'blocked' ? 'blocked' : c.state) }} />
          {paneStateText(c.state)}
        </span>
      </div>
      <p className="mt-0.5 text-[11.5px] text-fg-3">{where}</p>
      {c.activity && <p className="mt-0.5 text-[12px] leading-relaxed text-fg-2">{c.activity}</p>}
      <div className="mt-1.5">
        {c.kind === 'chat' ? (
          <Link to="/chat" className="text-[12px] font-medium text-accent hover:underline">
            Open the chat
          </Link>
        ) : (
          c.terminal && <ShowInHerdrButton terminal={c.terminal} what={c.label} disabled={actionsOff} />
        )}
      </div>
    </li>
  )
}

/** The Chief of Staff is every Hermes the CEO talks to: the Console chat and his Hermes panes in Herdr. */
function Conversations({ staff, office, actionsOff }: { staff: StaffMember; office: Office; actionsOff: boolean }) {
  const portfolio = usePortfolio()
  const names = useMemo(() => new Map((portfolio.data?.projects ?? []).map((p) => [p.slug, p.name])), [portfolio.data])
  const projectName = (slug: string) => names.get(slug) ?? slug
  const list = staff.conversations ?? []
  const first = firstName(staff.name)
  return (
    <Section title="Conversations">
      {list.length === 0 ? (
        <p className="text-[12.5px] text-fg-3">No conversations right now.</p>
      ) : (
        <ul aria-label={`${first}'s conversations`} className="space-y-2">
          {list.map((c, i) => (
            <ConversationRow key={`${c.kind}-${c.terminal ?? c.run_id ?? i}`} c={c} office={office} projectName={projectName} actionsOff={actionsOff} />
          ))}
        </ul>
      )}
      <p className="mt-2 text-[11.5px] leading-relaxed text-fg-3">Every Hermes you talk to is {first}: in the Console chat, or in a Herdr window you opened.</p>
    </Section>
  )
}

function ScorecardView({ card }: { card: Scorecard }) {
  const enough = card.jobs_finished >= card.judge_after
  const share = card.judge_after > 0 ? Math.min(1, card.jobs_finished / card.judge_after) : 1
  const rows: KeyValueRow[] = [
    ['Accepted on the first try', card.first_pass_rate == null ? '—' : `${formatRate(card.first_pass_rate)} (${card.accepted_first_pass} of ${card.reviewed} reviewed)`],
    ['Sent back for rework', String(card.rework)],
    ['Got stuck and needed you', card.blocked_rate == null ? '—' : `${formatRate(card.blocked_rate)} (${card.blocked} of ${card.jobs_started} jobs)`],
    ['Typical time per job', formatMinutes(card.median_cycle_minutes)],
    ['Overruled by you', String(card.overrides)],
    ['Tokens per accepted job', card.tokens_per_accepted == null ? 'not measured yet' : card.tokens_per_accepted.toLocaleString()],
  ]
  return (
    <div data-testid="scorecard" className="space-y-2.5">
      <div>
        <p className="text-[13px] text-fg" data-testid="scorecard-progress">
          {enough ? `${card.jobs_finished} finished jobs` : `${card.jobs_finished} of ${card.judge_after} finished jobs`}
        </p>
        <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-tint/[0.06]" aria-hidden>
          <div className="h-full rounded-full bg-accent/70" style={{ width: `${Math.round(share * 100)}%` }} />
        </div>
      </div>
      {!enough && <p className="text-[12px] text-unranked/90">Too early to judge: about {card.judge_after} finished jobs are needed.</p>}
      <KeyValue rows={rows} />
      <p className="text-[11.5px] text-fg-3">This informs your judgment; nothing happens automatically.</p>
    </div>
  )
}

export interface EmployeeCardProps {
  staff: StaffMember
  /** The person as they were when the card opened (keeps a raised hand's answer on screen once it is gone). */
  asked: StaffMember
  /** No longer on staff (fired since the card opened). */
  gone: boolean
  office: Office
  outcome?: OfficeOutcome
  pending?: OfficeActionKind
  onClose: () => void
  onResume: () => void
  onFire: (req: FireRequest) => Promise<OfficeOutcome>
  onReview: (verdict: 'accept' | 'rework', note?: string) => Promise<OfficeOutcome>
  onApprovalAnswered: () => void
  /** Approval answers and Show in Herdr are disabled: the office could not be refreshed. */
  actionsOff: boolean
}

export function EmployeeCard({ staff, asked, gone, office, outcome, pending, onClose, onResume, onFire, onReview, onApprovalAnswered, actionsOff }: EmployeeCardProps) {
  const [fireOpen, setFireOpen] = useState(false)
  const [fireError, setFireError] = useState<string | null>(null)
  // The job whose report is open: held by name, so a newer job arriving does not swap what is being read.
  const [reportJob, setReportJob] = useState<string | null>(null)
  const room = office.rooms.find((r) => r.id === staff.room)
  const job = staff.job
  const unread = reviewsUnread(office)
  const waiting = waitingLine(staff, unread)
  const busy = pending != null
  const first = firstName(staff.name)
  const isChief = chiefOfStaff(office)?.slug === staff.slug

  const confirmFire = async (req: FireRequest) => {
    setFireError(null)
    const result = await onFire(req)
    if (result.ok) setFireOpen(false)
    else setFireError(result.text)
  }

  const about: KeyValueRow[] = [
    ['Title', staff.title],
    ['Level', TIER_LABEL[staff.tier] ?? staff.tier],
    ['Department', room?.name ?? staff.room],
    ['Reports to', staff.manager_label],
    ['Persona file', staff.agent_kind === 'profile' ? `${staff.agent_file} (${MASTER_CONTROL} itself)` : staff.agent_file, { mono: staff.agent_kind !== 'profile' }],
    ['Model', modelLabel(staff.model)],
    ['Hired', formatDay(staff.hired_at)],
  ]

  return (
    <SidePanel
      open
      onClose={onClose}
      testId="employee-card"
      width={500}
      title={staff.name}
      subtitle={`${staff.title} · ${room?.name ?? staff.room}`}
      header={
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          <StatusChip staff={staff} unread={unread} />
          <span className="inline-flex h-[20px] items-center rounded-full border px-2 text-[11px] font-medium text-fg-2" style={{ borderColor: `color-mix(in srgb, ${roomColour(staff.room)} 45%, transparent)` } as CSSProperties}>
            {TIER_LABEL[staff.tier] ?? staff.tier}
          </span>
          {gone && <span className="inline-flex h-[20px] items-center rounded-full border border-attention/40 px-2 text-[11px] font-medium text-attention">No longer on staff</span>}
        </div>
      }
    >
      {outcome && <OutcomeLine outcome={outcome} />}
      <div className="divide-y divide-line anim-fade-up">
        <Section title="Right now">
          <p className="text-[13px] text-fg" data-testid="employee-now">
            {sentence(staffWords(staff, unread))}
          </p>
          {waiting && (
            <p data-testid="employee-next" className={cn('mt-0.5 text-[12.5px]', waiting.late ? 'font-medium text-unranked' : 'text-fg-2')}>
              {waiting.text}
            </p>
          )}
          {/* While the answer card is up, the activity is the command it shows. */}
          {(gone || !cardShowing(staff)) && <p className="mt-0.5 text-[12.5px] leading-relaxed text-fg-2">{shownActivity(staff) ?? 'Nothing to report.'}</p>}
        </Section>

        {(staff.status === 'blocked' || asked.status === 'blocked') && !gone && <ApprovalBlock staff={staff} asked={asked} onAnswered={onApprovalAnswered} actionsOff={actionsOff} />}

        {isChief && !gone && <Conversations staff={staff} office={office} actionsOff={actionsOff} />}

        {job && (
          <Section title="Current job">
            <KeyValue
              rows={[
                ['Task', job.task ?? '—'],
                ['Project', job.project ?? '—'],
                ['State', jobStateText(job.state)],
                ['Review', reviewText(job, unread) ?? '—'],
                ['Runs on', runtimeLabel(job.runtime)],
                ['Mode', modeLabel(job.mode)],
                ['Started', when(job.started_at)],
                ['Finished', job.finished_at ? when(job.finished_at) : job.state === 'unknown' ? 'Unknown' : 'Not yet'],
              ]}
            />
            <ActionButton className="mt-3" onClick={() => setReportJob(job.name)}>
              Open full report
            </ActionButton>
            {!gone && <ReviewActions key={job.name} staff={staff} unread={unread} pending={pending} onReview={onReview} />}
            {job.agent_id && <LiveScreen agentId={job.agent_id} />}
          </Section>
        )}

        <Section title="Scorecard">
          <ScorecardView card={staff.scorecard} />
        </Section>

        {!gone && (
          <Section title="Your decisions">
            <div className="flex flex-wrap items-center gap-2">
              {/* Pause is a message, not an action: it opens a draft he sends himself, or not. */}
              {staff.status === 'paused' ? (
                <ActionButton tone="primary" disabled={busy} onClick={onResume}>
                  <Play className="size-3.5" aria-hidden />
                  Resume
                </ActionButton>
              ) : (
                <ActionButton
                  onClick={() =>
                    openAsk({
                      about: { title: staff.name, link: `/team?pane=office&staff=${encodeURIComponent(staff.slug)}` },
                      draft: `Please pause ${staff.name}: give them no new work until I say.`,
                    })
                  }
                >
                  <Pause className="size-3.5" aria-hidden />
                  Ask {MASTER_CONTROL} to pause {first}
                </ActionButton>
              )}
              <ActionButton
                tone="danger"
                disabled={busy}
                onClick={() => {
                  setFireError(null)
                  setFireOpen(true)
                }}
              >
                <UserX className="size-3.5" aria-hidden />
                Fire…
              </ActionButton>
              {pending === 'resume' && <span className="text-[11.5px] text-fg-3">Working…</span>}
            </div>
            <p className="mt-2 text-[11.5px] leading-relaxed text-fg-3">
              {staff.status === 'paused'
                ? `${first} takes no new work while paused. Resume puts them back at their desk.`
                : `The pause button only writes a draft. Nothing is sent to ${MASTER_CONTROL} until you press Send.`}
            </p>
          </Section>
        )}

        <Section title="About">
          <KeyValue rows={about} />
        </Section>
      </div>
      {reportJob && <ReportViewer job={reportJob} onClose={() => setReportJob(null)} />}
      {fireOpen && <FireDialog staff={staff} pending={pending === 'fire'} error={fireError} onCancel={() => setFireOpen(false)} onConfirm={(req) => void confirmFire(req)} />}
    </SidePanel>
  )
}

const REASON_MAX = 500

/** "Fire Parker Reed?": what will happen, a required reason, and a red confirm button. */
export function FireDialog({ staff, pending, error, onCancel, onConfirm }: { staff: StaffMember; pending: boolean; error: string | null; onCancel: () => void; onConfirm: (req: FireRequest) => void }) {
  const [reason, setReason] = useState('')
  const [stopLive, setStopLive] = useState(false)
  const titleId = useId()
  const reasonId = useId()
  const countId = useId()
  const textRef = useRef<HTMLTextAreaElement>(null)
  const trimmed = reason.trim()
  const valid = trimmed.length >= 1 && trimmed.length <= REASON_MAX
  const first = firstName(staff.name)

  useEffect(() => {
    const before = document.activeElement as HTMLElement | null
    textRef.current?.focus()
    return () => before?.focus?.()
  }, [])

  return createPortal(
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-scrim/60 p-4"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget && !pending) onCancel()
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        data-testid="fire-dialog"
        className="office glass-strong w-full max-w-[480px] rounded-panel p-5 anim-fade-up"
        onKeyDown={(e) => {
          if (e.key === 'Escape') {
            e.stopPropagation()
            if (!pending) onCancel()
            return
          }
          if (e.key !== 'Tab') return
          // Keep the keyboard inside the dialog while it is open.
          const focusable = [...e.currentTarget.querySelectorAll<HTMLElement>('button, textarea, input')].filter((el) => !el.hasAttribute('disabled'))
          const first = focusable[0]
          const last = focusable.at(-1)
          if (!first || !last) return
          if (e.shiftKey && document.activeElement === first) {
            e.preventDefault()
            last.focus()
          } else if (!e.shiftKey && document.activeElement === last) {
            e.preventDefault()
            first.focus()
          }
        }}
      >
        <h2 id={titleId} className="text-[16px] font-semibold tracking-[-0.01em] text-fg">
          Fire {staff.name}?
        </h2>
        <p className="mt-2 text-[12.5px] text-fg-2">What will happen:</p>
        <ul className="mt-1 list-disc space-y-1 pl-5 text-[12.5px] leading-relaxed text-fg-2">
          <li>{first} stops taking new work.</li>
          <li>A job they are running finishes, unless you tick “Stop their running job now”.</li>
          <li>Their persona is retired to the former-staff folder, so they can be hired again.</li>
          <li>Their seat shows as vacant.</li>
        </ul>
        {staff.agent_kind === 'profile' && (
          <p data-testid="fire-orchestrator-note" className="mt-3 rounded-md border border-unranked/30 bg-unranked/10 px-3 py-2 text-[12px] leading-relaxed text-unranked">
            {first} is {MASTER_CONTROL}: the chat keeps working, with {first}’s seat shown as vacant until you name a new {staff.title}.
          </p>
        )}
        <label className="mt-4 flex items-center gap-2 text-[12.5px] text-fg-2">
          <input type="checkbox" checked={stopLive} onChange={(e) => setStopLive(e.target.checked)} className="size-3.5 accent-[var(--color-attention)]" />
          Stop their running job now
        </label>
        <label htmlFor={reasonId} className="mt-4 block text-[12.5px] font-medium text-fg">
          Why are you letting {first} go? <span className="font-normal text-fg-3">(required)</span>
        </label>
        <textarea
          id={reasonId}
          ref={textRef}
          rows={3}
          required
          aria-required="true"
          aria-describedby={countId}
          maxLength={REASON_MAX}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          placeholder="For example: kept getting stuck on simple jobs"
          className="mt-1 w-full resize-y rounded-md border border-line-strong bg-well/30 px-2.5 py-2 text-[12.5px] text-fg placeholder:text-fg-4 focus:border-attention/60 focus:outline-none"
        />
        <p id={countId} className="mt-0.5 text-right font-mono text-[10.5px] text-fg-4">
          {trimmed.length} / {REASON_MAX}
        </p>
        {error && (
          <p role="alert" className="mt-2 rounded-md border border-attention/40 bg-attention/10 px-3 py-2 text-[12px] text-attention">
            {error}
          </p>
        )}
        <div className="mt-4 flex flex-wrap items-center justify-end gap-2">
          <ActionButton onClick={onCancel} disabled={pending}>
            Cancel
          </ActionButton>
          <button
            type="button"
            disabled={!valid || pending}
            onClick={() => onConfirm({ reason: trimmed, stop_live: stopLive })}
            className="rounded-md border border-attention bg-attention px-3 py-1.5 text-[12.5px] font-semibold text-on-attention transition-colors duration-150 enabled:hover:bg-attention/85 disabled:cursor-not-allowed disabled:opacity-40"
          >
            {pending ? 'Firing…' : `Fire ${staff.name}`}
          </button>
        </div>
      </div>
    </div>,
    document.body,
  )
}

/** What a raised hand is about: the prompt, its command and the answers, without opening the whole card. */
export function ApprovalPanel({ staff, asked, office, onClose, onOpenCard, onAnswered, actionsOff }: { staff: StaffMember; asked: StaffMember; office: Office; onClose: () => void; onOpenCard: () => void; onAnswered: () => void; actionsOff: boolean }) {
  const room = office.rooms.find((r) => r.id === staff.room)
  return (
    <SidePanel open onClose={onClose} testId="approval-panel" width={460} title={`${staff.name} needs you`} subtitle={`${staff.title} · ${room?.name ?? staff.room}`}>
      <div className="divide-y divide-line anim-fade-up">
        <ApprovalBlock staff={staff} asked={asked} onAnswered={onAnswered} actionsOff={actionsOff} />
        {staff.job && (
          <Section title="Their job">
            <KeyValue
              rows={[
                ['Task', staff.job.task ?? '—'],
                ['Project', staff.job.project ?? '—'],
                ['Started', when(staff.job.started_at)],
              ]}
            />
          </Section>
        )}
        <div className="px-4 py-3">
          <ActionButton onClick={onOpenCard}>Open {firstName(staff.name)}’s employee card</ActionButton>
        </div>
      </div>
    </SidePanel>
  )
}

/** An empty seat: who could fill it, and that hiring goes through the Chief of Staff. */
export function VacancyPanel({ vacancy, office, onClose }: { vacancy: Vacancy; office: Office; onClose: () => void }) {
  const room = office.rooms.find((r) => r.id === vacancy.room)
  const chief = chiefOfStaff(office)
  return (
    <SidePanel open onClose={onClose} testId="vacancy-panel" width={460} title={`Vacant: ${vacancy.title}`} subtitle={room?.name ?? vacancy.room}>
      <div className="divide-y divide-line anim-fade-up">
        <Section title="The seat">
          <KeyValue
            rows={[
              ['Department', room?.name ?? vacancy.room],
              ['Level', TIER_LABEL[vacancy.tier] ?? vacancy.tier],
              ['Reports to', seatHolderLabel(office, vacancy.reports_to_seat)],
            ]}
          />
        </Section>
        <Section title="Who could fill it">
          {vacancy.candidates.length ? (
            <>
              <p className="mb-1.5 text-[12px] text-fg-3">Personas on the bench that fit this seat:</p>
              <ul className="flex flex-wrap gap-1.5" data-testid="vacancy-candidates">
                {vacancy.candidates.map((c) => (
                  <li key={c} className="rounded-md border border-line-strong bg-tint/5 px-2 py-0.5 font-mono text-[11.5px] text-fg-2">
                    {c}
                  </li>
                ))}
              </ul>
            </>
          ) : (
            <p className="text-[12.5px] text-fg-3">Nobody on the bench fits this seat yet.</p>
          )}
        </Section>
        <Section title="How to hire">
          <p className="text-[12.5px] leading-relaxed text-fg-2">
            Hiring is done by asking {chief ? `${chief.name}, your ${chief.title},` : 'your Chief of Staff'} in Chat, for example: “Hire a {vacancy.title} for {room?.name ?? 'the team'} from the bench.”
          </p>
        </Section>
      </div>
    </SidePanel>
  )
}
