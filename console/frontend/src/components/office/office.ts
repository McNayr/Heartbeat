/**
 * Office view data: plain-language labels, the colours a person is drawn in, how the staff fill the rooms, the org
 * tree, and the Fire / Pause / Resume / review actions. Pure helpers live here so the .tsx files export components only.
 */
import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useState } from 'react'
import { qk } from '../../api/queries'
import type { HerdrAgent, Office, OfficeJob, OfficeRoom, StaffActionResult, StaffMember, StaffStatus, StaffTier, Vacancy, Visitor } from '../../api/types'
import { MASTER_CONTROL } from '../../lib/names'
import { rawText, sendWords } from '../../lib/noAnswer'
import { parseTs } from '../../lib/time'

// ------------------------------------------------------------------ words

export const TIER_LABEL: Record<StaffTier, string> = {
  board: 'Board',
  management: 'Management',
  middle: 'Middle management',
  employee: 'Employee',
}

/** Lower case, for the character's spoken label: "Parker Reed, Frontend Developer: working. Editing …". */
export const STATUS_WORDS: Record<StaffStatus, string> = {
  working: 'working',
  blocked: 'waiting for you',
  done: 'finished, waiting for review',
  error: 'stopped with a problem',
  idle: 'idle, no job right now',
  paused: 'paused, on a break',
  unknown: 'state unknown',
}

export function statusWords(status: StaffStatus | string): string {
  return STATUS_WORDS[status as StaffStatus] ?? status
}

export const STATUS_COLOR: Record<StaffStatus, string> = {
  working: 'var(--color-active)',
  blocked: 'var(--color-unranked)',
  done: 'var(--color-ready)',
  error: 'var(--color-attention)',
  idle: 'var(--color-idle)',
  paused: 'var(--color-paused)',
  unknown: 'var(--color-unknown)',
}

export function statusColor(status: StaffStatus | string): string {
  return STATUS_COLOR[status as StaffStatus] ?? 'var(--color-unknown)'
}

/** Whether the verdict on a job is the CEO's: escalated to him, or nobody but him reviews it. Never guessed from its state. */
export function isHisToReview(job: OfficeJob | null | undefined): boolean {
  return job?.stage === 'escalated' || (job?.stage === 'awaiting_lead' && job.reviewer === 'ceo')
}

const REVIEW_UNKNOWN = 'Review status unknown'

/**
 * A job that ended with an error goes to Master Control, not to its lead: Master Control's own tick goes through every
 * finished job of every mode, failed ones included (scripts/handoff.py lists edit jobs only). His own stays his.
 */
function failedToMasterControl(job: OfficeJob): boolean {
  return job.state === 'error' && job.stage === 'awaiting_lead' && job.reviewer !== 'ceo' && !!job.waiting_on
}

/** Whether verdicts may be missing: a job not marked as his may then have been escalated to him. */
export function reviewsUnread(office: Office): boolean {
  return office.unread.includes('ledger')
}

/** The employee card's one line on a finished job that is not his to decide. `unread`: see reviewsUnread. */
export function reviewLine(job: OfficeJob, name: string, unread: boolean): string {
  if (unread && !isHisToReview(job)) return `${REVIEW_UNKNOWN}: some company records could not be read.`
  // An unread exit file stops the handoff (scripts/handoff.py): say who is next, not that a review is running.
  if (job.state === 'unknown' && job.waiting_on && (job.stage === 'awaiting_lead' || job.stage === 'awaiting_avery')) {
    return `It is not known whether this job finished. ${job.stage === 'awaiting_avery' ? MASTER_CONTROL : job.waiting_on} is next to review it.`
  }
  switch (job.stage) {
    case 'awaiting_lead':
      return job.waiting_on ? `${failedToMasterControl(job) ? MASTER_CONTROL : job.waiting_on} is next to review this.` : 'Review status unknown.'
    case 'awaiting_avery':
      return job.waiting_on ? `${MASTER_CONTROL} is next to review this.` : 'Review status unknown.'
    case 'sent_back':
      return `Sent back to ${firstName(name)}.`
    case 'closed':
      return 'Closed.'
    default:
      return 'Review status unknown.'
  }
}

/** Where a job stands in the review chain: "Waiting for Morgan", "Sent back for rework", "Escalated to you". */
export function reviewText(job: OfficeJob | null | undefined, unread: boolean): string | null {
  const text = stageText(job)
  return text && unread && !isHisToReview(job) ? REVIEW_UNKNOWN : text
}

function stageText(job: OfficeJob | null | undefined): string | null {
  if (job?.stage === 'escalated') return 'Escalated to you'
  if (job?.stage === 'sent_back') return 'Sent back for rework'
  if (job?.stage === 'closed') return 'Closed'
  if (job && failedToMasterControl(job)) return `Waiting for ${MASTER_CONTROL}`
  if (job?.stage === 'awaiting_avery' && job.waiting_on) return `Waiting for ${MASTER_CONTROL}`
  const who = job?.waiting_on
  if (who) return `Waiting for ${who === 'the CEO' ? who : firstName(who)}`
  return hasEnded(job) ? 'Review status unknown' : null
}

/** A job that is over: finished, stopped, or ended in a way nobody could read (state `unknown`). */
export function hasEnded(job: OfficeJob | null | undefined): boolean {
  return job?.state === 'done' || job?.state === 'error' || job?.state === 'unknown'
}

/** A desk showing a job whose exit file could not be read. A desk can be `unknown` for other reasons (the tick). */
function endingUnknown(s: StaffMember): boolean {
  return s.status === 'unknown' && s.job?.state === 'unknown'
}

/** What happens next to a finished job, from its stage and reviewer; null when the backend gives no stage. */
function nextStep(job: OfficeJob): string | null {
  switch (job.stage) {
    case undefined:
      return null
    case 'awaiting_lead':
      if (job.reviewer === 'ceo') return 'Waiting for your review'
      if (failedToMasterControl(job)) return `Waiting for ${MASTER_CONTROL}`
      return job.waiting_on ? `Waiting for ${firstName(job.waiting_on)}'s review` : 'Review status unknown'
    case 'awaiting_avery':
      return job.waiting_on ? `Waiting for ${MASTER_CONTROL}` : 'Review status unknown'
    case 'sent_back':
      return 'Sent back, not restarted yet'
    case 'escalated':
      return 'Waiting for your decision'
    case 'closed':
      return 'Closed'
    default:
      return 'Review status unknown'
  }
}

/** A finished person waiting longer than this stands out. */
const LATE_AFTER_MIN = 30

/** A finished person's next step and the whole minutes since finished_at; null for everyone else. */
export function waitingLine(s: StaffMember, unread: boolean, now: number = Date.now()): { text: string; late: boolean } | null {
  if ((s.status !== 'done' && s.status !== 'error' && !endingUnknown(s)) || !s.job) return null
  const step = nextStep(s.job)
  if (!step) return null
  const next = unread && !isHisToReview(s.job) ? REVIEW_UNKNOWN : step
  const finished = s.job.finished_at ? parseTs(s.job.finished_at) : null
  if (finished == null) return { text: `${next} · waited n/a`, late: false }
  const minutes = Math.max(0, Math.floor((now - finished) / 60_000))
  return { text: `${next} · ${minutes} min`, late: minutes > LATE_AFTER_MIN }
}

/** A person's status in words; a finished job says where its review stands. */
export function staffWords(s: StaffMember, unread: boolean): string {
  const review = s.status === 'done' ? reviewText(s.job, unread) : null
  return review ? `finished, ${review.charAt(0).toLowerCase()}${review.slice(1)}` : statusWords(s.status)
}

/** What a person is doing, to read. A blocked desk's own `activity` can be the raw prompt, secrets included: the page only sends that back. */
export function shownActivity(s: StaffMember): string | null {
  return s.status === 'blocked' ? (s.approval?.description ?? s.activity) : s.activity
}

export function staffLabel(s: StaffMember, unread: boolean): string {
  const activity = shownActivity(s)
  return `${s.name}, ${s.title}: ${staffWords(s, unread)}${activity ? `. ${activity}` : ''}`
}

export function vacancyLabel(v: Vacancy): string {
  return `Vacant: ${v.title}. See who could fill this seat`
}

export function firstName(name: string): string {
  return name.trim().split(/\s+/)[0] ?? name
}

/** "Robin Vale" → "RV", "Inés Ortega" → "IO", "Avery" → "A". */
export function initials(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean)
  const first = Array.from(words[0] ?? '?')[0] ?? '?'
  const last = words.length > 1 ? Array.from(words.at(-1)!)[0] ?? '' : ''
  return `${first}${last}`.toUpperCase()
}

/** What a blocked person waits for, when the Console cannot answer it itself. */
export function waitingFor(s: StaffMember): string {
  const first = firstName(s.name)
  switch (s.approval?.kind) {
    case 'question':
      return `${first} has a question for you.`
    case 'auth':
      return `${first} is waiting for someone to sign in.`
    case 'permission':
      return `${first} needs your approval.`
    default:
      return `${first} is stuck and waiting for you.`
  }
}

export function bubbleLabel(s: StaffMember): string {
  const what = s.approval?.description ?? s.activity
  return `${waitingFor(s).replace(/\.$/, '')}${what ? `: ${what}` : ''}`
}

const RUNTIME_LABEL: Record<string, string> = {
  claude: 'Claude Code',
  codex: 'Codex',
  agy: 'Antigravity',
  hermes: 'Hermes',
  'worker-a': 'Hermes worker A',
  'worker-b': 'Hermes worker B',
}

export function runtimeLabel(runtime: string | null | undefined): string {
  if (!runtime) return '—'
  return RUNTIME_LABEL[runtime] ?? runtime
}

const MODE_LABEL: Record<string, string> = {
  ask: 'Look only (changes nothing)',
  edit: 'Allowed to edit files',
  session: 'In a terminal you can watch',
}

export function modeLabel(mode: string | null | undefined): string {
  if (!mode) return '—'
  return MODE_LABEL[mode] ?? mode
}

const JOB_STATE_TEXT: Record<string, string> = {
  working: 'Working on it',
  blocked: 'Waiting for you',
  done: 'Finished',
  error: 'Stopped with a problem',
  idle: 'Not running',
  unknown: 'Unknown: its exit file could not be read',
}

export function jobStateText(state: string | null | undefined): string {
  if (!state) return '—'
  return JOB_STATE_TEXT[state] ?? state
}

export function modelLabel(model: string | null | undefined): string {
  if (!model) return 'Default'
  if (model === 'inherit') return 'Default (inherited)'
  return model
}

/** "2026-12-26" → "Dec 26, 2026", read as a calendar day (no time-zone shift). */
export function formatDay(day: string | null | undefined): string {
  if (!day) return '—'
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(day)
  const d = m ? new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])) : new Date(day)
  if (Number.isNaN(d.getTime())) return day
  return d.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' })
}

export function formatRate(rate: number | null | undefined): string {
  return rate == null ? '—' : `${Math.round(rate * 100)}%`
}

export function formatMinutes(minutes: number | null | undefined): string {
  if (minutes == null) return '—'
  if (minutes < 1) return 'under a minute'
  if (minutes < 90) return `${Math.round(minutes)} min`
  return `${(minutes / 60).toFixed(1).replace(/\.0$/, '')} h`
}

/** The ticker's time: "13:25" today, "Dec 25 13:25" on another day. */
export function eventTime(iso: string, now: number = Date.now()): string {
  const t = parseTs(iso)
  if (t == null) return ''
  const d = new Date(t)
  const time = d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })
  return d.toDateString() === new Date(now).toDateString() ? time : `${d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })} ${time}`
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`
}

export function matchesSearch(s: StaffMember, needle: string): boolean {
  if (!needle) return true
  return [s.name, s.title, s.activity ?? '', s.agent_file, s.job?.project ?? '', s.job?.task ?? ''].some((v) => v.toLowerCase().includes(needle))
}

/** The herdr row ApprovalControls answers: the job's terminal, blocked on the person's own prompt (their activity). */
export function approvalAgent(s: StaffMember): HerdrAgent | null {
  const a = s.approval
  if (!a) return null
  return {
    id: a.terminal,
    name: `${s.name}'s terminal`,
    kind: s.job?.runtime ?? 'agent',
    state: s.status === 'blocked' ? 'blocked' : 'idle',
    workspace: '',
    tab: '',
    pane: a.terminal,
    cwd: '',
    last_output: [],
    lifecycle: 'live',
    blocked_kind: a.kind,
    activity: s.activity,
    explain: a.explain ?? null,
    ...(a.choices ? { choices: a.choices } : {}),
  }
}

// ------------------------------------------------------------------ colours

function hash(text: string): number {
  let h = 0x811c9dc5
  for (let i = 0; i < text.length; i++) {
    h ^= text.charCodeAt(i)
    h = Math.imul(h, 0x01000193)
  }
  return h >>> 0
}

/** Rooms with a colour of their own; the values are the --office-room-* tokens in themes/themes.css. */
const NAMED_ROOMS = ['board', 'ceo', 'ventures', 'technology', 'operations', 'security', 'knowledge', 'breakroom']
const SPARE_COUNT = 6

/** A department's colour: the people's shirts, the carpet tint and the room sign. */
export function roomColour(roomId: string): string {
  return `var(--office-room-${NAMED_ROOMS.includes(roomId) ? roomId : `spare-${(hash(roomId) % SPARE_COUNT) + 1}`})`
}

const SKIN = ['#f3d2b3', '#e6b691', '#cf9671', '#a8724e', '#7c5239']
const HAIR = ['#2a211c', '#4b3324', '#6e4a2f', '#a4784a', '#1c1d22', '#9ea2ab', '#7a3424']
const DECOR = ['mug', 'plant', 'papers'] as const
export type DeskDecor = (typeof DECOR)[number]

export interface Looks {
  skin: string
  hair: string
  decor: DeskDecor
}

/** Each person always looks the same: skin, hair and the thing on their desk come from their slug. */
export function looksFor(slug: string): Looks {
  const h = hash(slug)
  return { skin: SKIN[h % SKIN.length]!, hair: HAIR[(h >>> 4) % HAIR.length]!, decor: DECOR[(h >>> 9) % DECOR.length]! }
}

/** Mixes any CSS colour (a hex or a var()) toward black (amount < 0) or white (amount > 0). */
export function shade(colour: string, amount: number): string {
  const keep = 100 - Math.round(Math.min(1, Math.abs(amount)) * 100)
  return `color-mix(in srgb, ${colour} ${keep}%, ${amount < 0 ? 'black' : 'white'})`
}

// ------------------------------------------------------------------ floor plan

export interface RoomPlan {
  room: OfficeRoom
  /** Everyone whose desk is in this room, paused people included (their desk shows a Paused plate). */
  staff: StaffMember[]
  vacancies: Vacancy[]
  /** The breakroom's guests: everyone paused, from any room. */
  guests: StaffMember[]
  head: StaffMember | null
  /** The head's seat is empty. */
  headVacancy: Vacancy | null
}

const OTHER_ROOM_ID = '__other'

/** The rooms in API order, each with its people; staff of a room the plan lacks get an extra room at the end. */
export function planFloor(office: Office): { rooms: RoomPlan[]; hasBreakroom: boolean } {
  const known = new Set(office.rooms.map((r) => r.id))
  const orphans = office.staff.filter((s) => !known.has(s.room))
  const rooms: OfficeRoom[] = orphans.length
    ? [...office.rooms, { id: OTHER_ROOM_ID, name: 'Other staff', kind: 'department', description: 'People whose room is not on the floor plan.', head: null, head_seat: null, projects: [], serves_all: false }]
    : office.rooms
  const breakroom = rooms.find((r) => r.kind === 'breakroom') ?? null
  const paused = office.staff.filter((s) => s.status === 'paused')
  const bySlug = new Map(office.staff.map((s) => [s.slug, s]))
  return {
    hasBreakroom: breakroom != null,
    rooms: rooms.map((room) => ({
      room,
      staff: room.id === OTHER_ROOM_ID ? orphans : office.staff.filter((s) => s.room === room.id),
      vacancies: office.vacancies.filter((v) => v.room === room.id),
      guests: room === breakroom ? paused : [],
      head: room.head ? bySlug.get(room.head) ?? null : null,
      headVacancy: !room.head && room.head_seat ? office.vacancies.find((v) => v.seat === room.head_seat) ?? null : null,
    })),
  }
}

/** Desks per row for a room of `n` desks, so rooms come out about as wide as they are tall. */
export function desksPerRow(n: number): number {
  if (n <= 4) return Math.max(1, n)
  return n <= 6 ? 3 : 4
}

/** The header's counts. */
export function staffCounts(office: Office) {
  const by = (status: StaffStatus) => office.staff.filter((s) => s.status === status).length
  return { staff: office.staff.length, working: by('working'), waiting: by('blocked'), review: office.staff.filter((s) => s.status === 'done' && !isHisToReview(s.job) && s.job?.stage !== 'sent_back').length, problem: by('error'), unknownEnding: office.staff.filter(endingUnknown).length, paused: by('paused'), vacant: office.vacancies.length }
}

// ------------------------------------------------------------------ org chart

export interface OrgNode {
  key: string
  seat: string
  staff: StaffMember | null
  vacancy: Vacancy | null
  children: OrgNode[]
}

/**
 * The org tree under the CEO: the Chief of Staff and the division heads at the top (reports_to_seat null), then
 * everyone nested by the seat they report to; vacancies sit where their seat is. The Board is returned apart.
 * A seat chain that names an unknown seat, or loops, reports to the CEO, so nobody drops out of the chart.
 */
export function buildOrg(office: Office): { board: StaffMember[]; boardVacancies: Vacancy[]; top: OrgNode[] } {
  const nodes: OrgNode[] = [
    ...office.staff.filter((s) => s.tier !== 'board').map((s) => ({ key: `staff:${s.slug}`, seat: s.seat, staff: s, vacancy: null, children: [] })),
    ...office.vacancies.filter((v) => v.tier !== 'board').map((v) => ({ key: `vacant:${v.seat}`, seat: v.seat, staff: null, vacancy: v, children: [] })),
  ]
  const bySeat = new Map(nodes.map((n) => [n.seat, n]))
  const parentSeat = (n: OrgNode) => (n.staff ? n.staff.reports_to_seat : n.vacancy?.reports_to_seat ?? null)
  const loops = (n: OrgNode) => {
    const seen = new Set<string>()
    for (let cur: OrgNode | undefined = n; cur; ) {
      if (seen.has(cur.seat)) return true
      seen.add(cur.seat)
      const p = parentSeat(cur)
      cur = p ? bySeat.get(p) : undefined
    }
    return false
  }
  const top: OrgNode[] = []
  for (const n of nodes) {
    const p = parentSeat(n)
    const parent = p ? bySeat.get(p) : undefined
    if (parent && parent !== n && !loops(n)) parent.children.push(n)
    else top.push(n)
  }
  return { board: office.staff.filter((s) => s.tier === 'board'), boardVacancies: office.vacancies.filter((v) => v.tier === 'board'), top }
}

/** "Morgan Hale, Software Lead" for the person in a seat, "Software Lead (vacant)", or "CEO" for no seat. */
export function seatHolderLabel(office: Office, seat: string | null): string {
  if (!seat) return 'CEO'
  const s = office.staff.find((x) => x.seat === seat)
  if (s) return `${s.name}, ${s.title}`
  const v = office.vacancies.find((x) => x.seat === seat)
  return v ? `${v.title} (vacant)` : seat
}

/** The Chief of Staff, who hires: the chief-of-staff seat's holder, else the orchestrator profile's. */
export function chiefOfStaff(office: Office): StaffMember | null {
  return office.staff.find((s) => s.seat === 'chief-of-staff') ?? office.staff.find((s) => s.agent_kind === 'profile') ?? null
}

// ------------------------------------------------------------------ every door: panes and conversations

const PANE_STATE_TEXT: Record<string, string> = {
  working: 'Working',
  blocked: 'Waiting for you',
  idle: 'Idle',
  done: 'Done',
  error: 'Stopped with a problem',
  unknown: 'No status',
}

/** A pane's or a conversation's state, in sentence case. */
export function paneStateText(state: string | null | undefined): string {
  if (!state) return 'No status'
  return PANE_STATE_TEXT[state] ?? state
}

/** "Claude Code in Heartbeat / 2" when the app and the Herdr space are known, else the backend's own label. */
export function visitorTitle(v: Visitor): string {
  if (v.app && v.space) return `${runtimeLabel(v.app)} in ${v.space} / ${v.tab || 'main'}`
  return v.label
}

/** Who opened a visitor, in plain words ('' when the backend does not say). */
export function startedByText(v: Visitor, chief: StaffMember | null): string {
  switch (v.started_by) {
    case 'you':
      return 'Started by you'
    case 'chief_of_staff':
      return chief ? `Started by ${firstName(chief.name)}` : 'Started by your Chief of Staff'
    case 'agent':
      return 'Started by another agent'
    default:
      return ''
  }
}

/** Agent panes the CEO started himself whose project belongs to this room (they sit in the room, not the lobby). */
export function roomVisitors(office: Office, roomId: string): Visitor[] {
  return office.visitors.filter((v) => v.started_by === 'you' && !v.conversation_of && v.room === roomId)
}

/** The lobby: every visitor that is neither one of the Chief of Staff's conversations nor seated in a room. */
export function lobbyVisitors(office: Office): Visitor[] {
  const rooms = new Set(office.rooms.map((r) => r.id))
  return office.visitors.filter((v) => !v.conversation_of && !(v.started_by === 'you' && v.room && rooms.has(v.room)))
}

/** "Show in Herdr" is offered for a Herdr terminal. */
export function canShowInHerdr(v: Visitor): boolean {
  return v.source === 'herdr' && !!v.terminal
}

// ------------------------------------------------------------------ actions

export type OfficeActionKind = 'fire' | 'pause' | 'resume' | 'accept' | 'rework'

export interface OfficeOutcome {
  kind: OfficeActionKind
  ok: boolean
  /** The script's one-line message (or what went wrong, in plain words). */
  text: string
  /** The browser's own words when nothing answered, for a copyable Details. */
  raw?: string
}

/**
 * Fire / Pause / Resume / review for every person: runs the call, keeps its outcome per staff slug (so it stays
 * visible after the refetch, even once a fired person left the staff list) and refetches the office. Work's verdicts
 * are kept per escalation instead.
 */
export function useOfficeActions() {
  const qc = useQueryClient()
  const [pending, setPending] = useState<Record<string, OfficeActionKind>>({})
  const [outcomes, setOutcomes] = useState<Record<string, OfficeOutcome>>({})

  const run = useCallback(
    async (slug: string, kind: OfficeActionKind, call: () => Promise<StaffActionResult>): Promise<OfficeOutcome> => {
      setPending((p) => ({ ...p, [slug]: kind }))
      setOutcomes(({ [slug]: _previous, ...rest }) => rest)
      let outcome: OfficeOutcome
      try {
        const r = await call()
        outcome = { kind, ok: r.ok, text: r.message || r.error || (r.ok ? 'Done.' : 'That did not work.') }
      } catch (err) {
        outcome = { kind, ok: false, text: sendWords('the request'), raw: rawText(err) }
      }
      setOutcomes((o) => ({ ...o, [slug]: outcome }))
      setPending(({ [slug]: _done, ...rest }) => rest)
      void qc.invalidateQueries({ queryKey: qk.office })
      return outcome
    },
    [qc],
  )

  return { pending, outcomes, run }
}
