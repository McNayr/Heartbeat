/**
 * The always-visible "who is working, who waits for you" pill in the status strip, with a popover (hover, focus or
 * click) listing each one, longest first. Reads the Office staff, the Herdr terminals and the active chat runs; a
 * terminal that belongs to a staff member's job is listed once, as that person.
 */
import { useId, useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { useAgents, useOffice } from '../../api/queries'
import { isActiveStatus } from '../../api/chatRuns'
import type { AgentsResponse, ChatRun, Office, StaffMember } from '../../api/types'
import { cn } from '../../lib/cn'
import { parseTs, relativeTime } from '../../lib/time'
import { agentParam } from '../../lib/urlState'
import { waitsForApproval } from '../agents/ApprovalControls'
import { useActiveRuns, useChatState } from '../chat/chatState'
import { isHisToReview } from '../office/office'

interface PillEntry {
  key: string
  waiting: boolean
  name: string
  note: string
  /** Epoch ms of `sinceWord`; null when the source gives no time. */
  since: number | null
  sinceWord: string
  /** A page to link to, or a chat to open. */
  target: { to: string } | { chat: string }
  /** How the job ended could not be read, so its terminal may still be working. */
  endingUnknown?: boolean
}

const since = (word: string, ...isos: Array<string | null | undefined>) => ({ sinceWord: word, since: isos.map(parseTs).find((t) => t != null) ?? null })

function staffEntry(s: StaffMember, lastActive: string | null | undefined): PillEntry | null {
  const base = { key: `staff:${s.slug}`, name: s.name }
  const card = { to: `/office?staff=${encodeURIComponent(s.slug)}` }
  const what = s.activity ?? s.job?.task ?? ''
  // A tick shows Master Control as working; her finished job is still his to review. Escalated ones come from `needs_you`.
  const jobDone = s.job?.state === 'done' || s.job?.state === 'error'
  if (s.status === 'working' && jobDone && s.job?.stage !== 'escalated' && isHisToReview(s.job)) {
    const note = s.job?.state === 'done' ? 'finished, waiting for your review' : 'stopped with a problem'
    return { ...base, waiting: true, note, target: card, ...since('finished', s.job?.finished_at) }
  }
  switch (s.status) {
    case 'working':
      return { ...base, waiting: false, note: what || 'working', target: card, ...since('started', s.job?.started_at) }
    case 'blocked':
      return {
        ...base,
        waiting: true,
        note: s.approval?.description ?? (what || 'waiting for you'),
        target: s.approval ? { to: `/office?approval=${encodeURIComponent(s.slug)}` } : card,
        ...(lastActive ? since('last active', lastActive) : since('started', s.job?.started_at)),
      }
    // A finished job is his only when he is its reviewer; escalated ones are listed from `needs_you`.
    case 'done':
    case 'error':
      if (!isHisToReview(s.job)) return null
      return { ...base, waiting: true, note: s.status === 'done' ? 'finished, waiting for your review' : 'stopped with a problem', target: card, ...since('finished', s.job?.finished_at) }
    // Only an unread exit file (job state `unknown`) is an ending; a desk can be unknown for other reasons (the tick).
    case 'unknown':
      if (s.job?.state !== 'unknown' || !isHisToReview(s.job)) return null
      return { ...base, waiting: true, note: 'how it ended is unknown', target: card, endingUnknown: true, ...since('started', s.job.started_at) }
    default:
      return null
  }
}

function buildEntries(office: Office | undefined, agents: AgentsResponse | undefined, runs: ChatRun[]): PillEntry[] {
  const out: PillEntry[] = []
  const terminals = agents?.herdr.available ? agents.herdr.agents : []
  const taken = new Set<string>()
  const escalations = office?.configured ? (office.needs_you ?? []) : []
  const escalated = new Set(escalations.map((n) => n.job))
  for (const n of escalations) {
    // Their card shows their newest job; an older escalated one is answered on Work, where the verdict buttons are.
    const onCard = office?.staff.some((s) => s.slug === n.slug && s.job?.name === n.job)
    out.push({ key: `review:${n.job}`, waiting: true, name: n.name, note: `escalated to you: ${n.reason}`, target: { to: onCard ? `/office?staff=${encodeURIComponent(n.slug)}` : '/work' }, ...since('escalated', n.at) })
  }
  for (const s of office?.configured ? office.staff : []) {
    const ids = [s.job?.agent_id, s.job?.terminal, s.approval?.terminal].filter((v): v is string => !!v)
    const entry = staffEntry(s, terminals.find((a) => ids.includes(a.id) || ids.includes(a.pane))?.last_active_at)
    const finished = s.status === 'done' || s.status === 'error'
    // A finished job's terminal stays theirs, listed or not: it must not come back as a loose agent. An unknown
    // ending listed here takes only a terminal in error: any other may still be working, or wait on a prompt.
    if (finished || (entry && !entry.endingUnknown)) for (const id of ids) taken.add(id)
    else if (entry) for (const a of terminals) if (a.state === 'error' && (ids.includes(a.id) || ids.includes(a.pane))) taken.add(a.id)
    if (entry && !((finished || entry.endingUnknown) && s.job && escalated.has(s.job.name))) out.push(entry)
  }
  for (const a of terminals) {
    if (a.role === 'pane' || a.lifecycle === 'finished' || taken.has(a.id) || taken.has(a.pane)) continue
    const waiting = a.state === 'blocked' || a.state === 'error'
    if (!waiting && a.state !== 'working') continue
    out.push({
      key: `herdr:${a.id}`,
      waiting,
      name: a.name,
      // A permission prompt arrives as the terminal shows it, secrets included: only its answer card prints it.
      note: waitsForApproval(a) ? 'waiting for your approval' : (a.activity ?? a.last_output.at(-1) ?? a.state),
      target: { to: `/agents?tab=herdr&agent=${encodeURIComponent(agentParam({ source: 'herdr', id: a.id }))}` },
      ...(a.last_active_at ? since('last active', a.last_active_at) : since('started', a.started_at)),
    })
  }
  for (const r of runs) {
    const waiting = r.status === 'waiting_for_approval'
    out.push({
      key: `chat:${r.run_id}`,
      waiting,
      name: 'Chat turn',
      note: waiting ? 'waiting for your approval' : (r.current ?? r.message),
      target: { chat: r.session_id },
      since: r.started_at * 1000,
      sinceWord: 'started',
    })
  }
  return out.sort((a, b) => (a.since ?? Infinity) - (b.since ?? Infinity))
}

/** Why this number can differ from the people counted on Today. */
const COUNTS = 'The working count is agent sessions, not people: your own are included, idle ones are not'

const ROW = 'flex w-full flex-col rounded-md px-2 py-1.5 text-left transition-colors duration-150 hover:bg-tint/[0.05] focus-visible:bg-tint/[0.05]'

export function LivePill() {
  const office = useOffice()
  const agents = useAgents()
  const listed = useActiveRuns()
  const chat = useChatState()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const panelId = useId()

  // A run this tab saw finish is over, even if the list has not been re-read yet.
  const runs = (listed.data ?? []).filter((r) => r.active && isActiveStatus(chat.runs[r.run_id]?.status ?? r.status))
  const entries = buildEntries(office.data, agents.data, runs.map((r) => ({ ...r, status: chat.runs[r.run_id]?.status ?? r.status })))
  const waiting = entries.filter((e) => e.waiting)
  const working = entries.filter((e) => !e.waiting)
  // The Office can answer without having read everything: an escalation may then be missing.
  const partial = office.data?.configured && (office.data.needs_you === null ? 'Could not check what needs you' : office.data.unread.length > 0 && 'Could not read some company records')
  // A source that failed, answered "unavailable" or has not answered yet may hide someone waiting.
  const unread = [
    (office.isError || (office.data?.configured === false && office.data.can_start === false)) && 'Office',
    (agents.isError || (agents.data?.herdr.available === false && !agents.data.herdr.never_set_up)) && 'Herdr',
    listed.isError && 'chat runs',
  ].filter(Boolean)
  const loading = [office.isPending && 'Office', agents.isPending && 'Herdr', listed.isPending && 'chat runs'].filter(Boolean)
  const gaps = [unread.length > 0 && `Could not read ${unread.join(', ')}`, partial, loading.length > 0 && `Still loading ${loading.join(', ')}`].filter((g): g is string => !!g)
  // With a gap, a count of zero is not known to be zero, and any other count is only a lower bound.
  const unsure = gaps.length > 0 && waiting.length === 0
  // The same for working: with a gap and nobody found, zero is not known.
  const unknown = gaps.length > 0 && working.length === 0

  const row = (e: PillEntry) => {
    const body = (
      <>
        <span className="flex items-baseline gap-2">
          <span className="min-w-0 truncate text-[12.5px] font-medium text-fg">{e.name}</span>
          {e.since != null && (
            <span className="ml-auto shrink-0 font-mono text-[10.5px] text-fg-4">
              {e.sinceWord} {relativeTime(new Date(e.since).toISOString())}
            </span>
          )}
        </span>
        <span className="truncate text-[11.5px] text-fg-3">{e.note}</span>
      </>
    )
    const { target } = e
    return (
      <li key={e.key} data-testid="live-row">
        {'to' in target ? (
          <Link to={target.to} className={ROW} onClick={() => setOpen(false)}>
            {body}
          </Link>
        ) : (
          <button
            type="button"
            className={ROW}
            onClick={() => {
              setOpen(false)
              chat.openChat(target.chat)
              void navigate('/chat')
            }}
          >
            {body}
          </button>
        )}
      </li>
    )
  }

  const group = (title: string, list: PillEntry[]) =>
    list.length > 0 && (
      <div>
        <h2 className="px-2 pt-1 pb-0.5 text-micro text-fg-4">{title}</h2>
        <ul aria-label={title}>{list.map(row)}</ul>
      </div>
    )

  return (
    <div
      className="relative"
      data-over-ask={open || undefined}
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
      onFocus={() => setOpen(true)}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false)
      }}
      onKeyDown={(e) => {
        if (e.key !== 'Escape' || !open) return
        // Close only the popover, not the view's open panel behind it.
        e.preventDefault()
        e.stopPropagation()
        setOpen(false)
      }}
    >
      <button
        type="button"
        data-testid="live-pill"
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        aria-label={[`Live agents: ${unknown ? 'working unknown' : `${working.length} working`}, ${unsure ? 'waiting for you unknown' : `${waiting.length} waiting for you`}`, ...gaps, COUNTS].join('. ') + '.'}
        onClick={() => setOpen(true)}
        className={cn(
          'flex h-[26px] items-center gap-2 rounded-full border px-2.5 font-mono text-[11.5px] whitespace-nowrap transition-colors duration-150',
          waiting.length ? 'border-unranked/40 bg-unranked/10' : 'border-line-strong hover:border-accent/50',
        )}
      >
        <span className={cn('flex items-center gap-1', working.length ? 'text-fg-2' : 'text-fg-4')}>
          <span aria-hidden className={cn('size-1.5 rounded-full', working.length ? 'bg-active anim-pulse' : 'bg-fg-4')} />
          {unknown ? '?' : `${working.length}${gaps.length > 0 ? '+' : ''}`} {working.length === 1 && gaps.length === 0 ? 'session' : 'sessions'} working
        </span>
        <span className={cn(waiting.length ? 'font-medium text-unranked' : 'text-fg-4')}>{unsure ? '?' : `${waiting.length}${gaps.length > 0 ? '+' : ''}`} waiting</span>
      </button>
      {open && (
        <div className="absolute top-full left-0 z-50 pt-1">
          <div id={panelId} role="region" aria-label="Live agents" className="max-h-[60vh] w-[340px] overflow-y-auto rounded-panel border border-line-strong bg-elevated p-1.5 shadow-lg">
            {group('Waiting for you', waiting)}
            {group('Working', working)}
            {entries.length === 0 && gaps.length === 0 && <p className="px-2 py-1.5 text-[12px] text-fg-3">Nobody is working or waiting for you.</p>}
            {gaps.map((g) => (
              <p key={g} className="px-2 py-1.5 text-[11.5px] text-attention">
                {g}; this list may be incomplete.
              </p>
            ))}
            <p className="px-2 py-1.5 text-[11px] text-fg-4">{COUNTS}.</p>
          </div>
        </div>
      )}
    </div>
  )
}
