/**
 * Office view data: plain-language labels, the colours a person is drawn in, how the staff fill the rooms, the org
 * tree, and the Fire / Pause / Resume / review actions. Pure helpers live here so the .tsx files export components only.
 */
import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useState } from 'react'
import { qk } from '../../api/queries'
import type { HerdrAgent, Office, OfficeRoom, StaffActionResult, StaffMember, StaffStatus, StaffTier, Vacancy, Visitor } from '../../api/types'
import { parseTs } from '../../lib/time'

// ------------------------------------------------------------------ words

export const TIER_LABEL: Record<StaffTier, string> = {
  board: 'Board',
  management: 'Management',
  middle: 'Middle management',
  employee: 'Employee',
}

/** Lower case, for the character's spoken label: "Kai Nakamura, Frontend Developer: working. Editing …". */
export const STATUS_WORDS: Record<StaffStatus, string> = {
  working: 'working',
  blocked: 'waiting for you',
  done: 'finished, waiting for your review',
  error: 'stopped with a problem',
  idle: 'idle, no job right now',
  paused: 'paused, on a break',
}

export function statusWords(status: StaffStatus | string): string {
  return STATUS_WORDS[status as StaffStatus] ?? status
}

/** Sentence case, for chips and the employee card. */
export function statusText(status: StaffStatus | string): string {
  const w = statusWords(status)
  return w.charAt(0).toUpperCase() + w.slice(1)
}

export const STATUS_COLOR: Record<StaffStatus, string> = {
  working: 'var(--color-active)',
  blocked: 'var(--color-unranked)',
  done: 'var(--color-ready)',
  error: 'var(--color-attention)',
  idle: 'var(--color-idle)',
  paused: 'var(--color-paused)',
}

export function statusColor(status: StaffStatus | string): string {
  return STATUS_COLOR[status as StaffStatus] ?? 'var(--color-unknown)'
}

export function staffLabel(s: StaffMember): string {
  return `${s.name}, ${s.title}: ${statusWords(s.status)}${s.activity ? `. ${s.activity}` : ''}`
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
  done: 'Finished, waiting for your review',
  error: 'Stopped with a problem',
  idle: 'Not running',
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

const ROOM_COLOURS: Record<string, string> = {
  board: '#a78bfa',
  ceo: '#8b9bff',
  ventures: '#e3a857',
  technology: '#3ccfc0',
  operations: '#f0906a',
  security: '#7fa6d8',
  knowledge: '#a3d27f',
  breakroom: '#c9a27e',
}
const SPARE_COLOURS = ['#e58fb5', '#6cc4e8', '#d4c25a', '#8fd0b0', '#c49ae8', '#e8a46c']

/** A department's colour: the people's shirts, the carpet tint and the room sign. */
export function roomColour(roomId: string): string {
  return ROOM_COLOURS[roomId] ?? SPARE_COLOURS[hash(roomId) % SPARE_COLOURS.length]!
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

/** Mixes a #rrggbb colour toward black (amount < 0) or white (amount > 0). */
export function shade(hex: string, amount: number): string {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex)
  if (!m) return hex
  const n = parseInt(m[1]!, 16)
  const target = amount < 0 ? 0 : 255
  const a = Math.min(1, Math.abs(amount))
  const mix = (c: number) => Math.round(c + (target - c) * a)
  const r = mix((n >> 16) & 255)
  const g = mix((n >> 8) & 255)
  const b = mix(n & 255)
  return `#${((1 << 24) | (r << 16) | (g << 8) | b).toString(16).slice(1)}`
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
  return { staff: office.staff.length, working: by('working'), waiting: by('blocked'), review: by('done'), problem: by('error'), paused: by('paused'), vacant: office.vacancies.length }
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

/** "Owen Mercer, Software Lead" for the person in a seat, "Software Lead (vacant)", or "CEO" for no seat. */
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
}

/**
 * Fire / Pause / Resume / review for every person: runs the call, keeps its outcome per staff slug (so it stays
 * visible after the refetch, even once a fired person left the staff list) and refetches the office.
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
        outcome = { kind, ok: false, text: `Could not reach the Console backend: ${err instanceof Error ? err.message : String(err)}` }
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
