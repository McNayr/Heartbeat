/**
 * What Team's first section says, worked out from the office (who), the terminals (what can be answered) and the runs
 * (what is running or over). Nothing is counted as read unless it was.
 */
import type { HerdrAgent, Office, StaffMember } from '../../api/types'
import { MASTER_CONTROL } from '../../lib/names'
import { parseTs } from '../../lib/time'
import { waitsForApproval } from '../agents/ApprovalControls'
import { chiefOfStaff, formatMinutes } from '../office/office'
import { whoName, type Run, type RunsDocument } from '../runs/runsModel'

export interface WaitingItem {
  key: string
  who: string
  /** The terminal row the shared approval card answers. Set only when its command can be put on screen. */
  agent: HerdrAgent | null
  terminal: string | null
  /** It waits in the Console chat, not in a terminal. */
  chat: boolean
  permission: boolean
  /** Blocked with no terminal and not in the chat: there is nothing here to answer. */
  blocked?: boolean
  note: string
}

const chiefName = (office: Office | undefined) => (office?.configured ? (chiefOfStaff(office)?.name ?? null) : null)

function personName(person: StaffMember, office: Office): string {
  return chiefOfStaff(office)?.slug === person.slug ? MASTER_CONTROL : person.name
}

function ownerOf(id: string, office: Office | undefined, runs: Run[]): string {
  if (office) {
    const person = office.staff.find((s) => s.approval?.terminal === id || s.job?.agent_id === id || s.job?.terminal === id)
    if (person) return personName(person, office)
    if (office.staff.some((s) => s.conversations?.some((c) => c.terminal === id))) return MASTER_CONTROL
  }
  const run = runs.find((r) => r.terminal === id)
  if (run) return run.who === 'You' ? 'Your terminal' : whoName(run, chiefName(office))
  return 'A terminal'
}

function noteFor(kind: string | null | undefined, permission: boolean): string {
  if (permission) return 'Needs your approval, but the command was not sent here. Read it in the terminal.'
  if (kind === 'question') return 'Has a question for you.'
  if (kind === 'auth') return 'Is waiting for someone to sign in.'
  return 'Is waiting for you.'
}

/** `terminals`: the Herdr rows, or undefined when they are not a current reading. */
export function waitingItems(office: Office | undefined, terminals: HerdrAgent[] | undefined, runs: Run[]): WaitingItem[] {
  const items: WaitingItem[] = []
  const seen = new Set<string>()
  for (const row of terminals ?? []) {
    seen.add(row.id)
    if (row.state !== 'blocked' || row.lifecycle === 'finished') continue
    const permission = waitsForApproval(row)
    const shown = permission && !!row.activity?.trim()
    items.push({ key: row.id, who: ownerOf(row.id, office, runs), agent: shown ? row : null, terminal: row.id, chat: false, permission, note: shown ? '' : noteFor(row.blocked_kind, permission) })
  }
  // People and jobs reported as waiting whose terminal is not among the rows: named, never answered from here.
  for (const person of office?.staff ?? []) {
    if (person.status !== 'blocked') continue
    const terminal = person.approval?.terminal ?? person.job?.terminal ?? null
    if (terminal && seen.has(terminal)) continue
    if (terminal) seen.add(terminal)
    const chat = !terminal && chiefOfStaff(office!)?.slug === person.slug
    const permission = chat || person.approval?.kind === 'permission'
    const note = chat ? 'Is waiting for your OK in the chat.' : noteFor(person.approval?.kind, permission)
    items.push({ key: `staff:${person.slug}`, who: personName(person, office!), agent: null, terminal, chat, permission, note })
  }
  for (const run of runs) {
    if (run.state !== 'blocked') continue
    if (run.source === 'chat') {
      if (!items.some((i) => i.chat)) items.push({ key: run.id, who: MASTER_CONTROL, agent: null, terminal: null, chat: true, permission: true, note: 'Is waiting for your OK in the chat.' })
    } else if (run.terminal && !seen.has(run.terminal)) {
      seen.add(run.terminal)
      items.push({ key: run.id, who: ownerOf(run.terminal, office, runs), agent: null, terminal: run.terminal, chat: false, permission: false, note: 'Is waiting for you.' })
    } else if (!run.terminal) {
      const who = runWho(run, office)
      items.push({ key: run.id, who, agent: null, terminal: null, chat: false, permission: false, blocked: true, note: `Blocked: ${runTitle(run, who)}` })
    }
  }
  return items
}

/** "2 need your approval" and "1 is blocked", each only when there is one to count. */
export function waitingCounts(items: WaitingItem[]): string[] {
  const asks = items.filter((i) => !i.blocked)
  const n = asks.length
  const blocked = items.length - n
  const out: string[] = []
  if (n) out.push(`${n} ${n === 1 ? 'needs' : 'need'} ${asks.every((i) => i.permission) ? 'your approval' : 'you'}`)
  if (blocked) out.push(`${blocked} ${are(blocked)} blocked`)
  return out
}

/** A name to read. Never `what`: it can be the very text the title rule rejected. */
export function runTitle(run: Run, who: string): string {
  if (run.plain_title) return run.plain_title
  return run.who === 'You' ? 'A terminal you opened' : `Job for ${who}`
}

export function runWho(run: Run, office: Office | undefined): string {
  return whoName(run, chiefName(office))
}

/** Whole minutes a run has been going, or null when it has no start time. */
export function runMinutes(run: Run, now: number): number | null {
  const start = parseTs(run.since)
  return start == null ? null : Math.max(0, Math.floor((now - start) / 60_000))
}

export const runningRuns = (runs: Run[]) => runs.filter((r) => r.state === 'working')

/** A failed run that cannot be placed in any window, so it is never left out of one. */
export const lostEnd = (r: Run) => r.state === 'error' && parseTs(r.last_activity_at) == null

/** What ended in the last `hours`, and every failure with no end time. Problems first, then newest first. */
export function endedRuns(runs: Run[], now: number, hours: number): Run[] {
  const from = now - hours * 3_600_000
  const at = (r: Run) => parseTs(r.last_activity_at) ?? 0
  return runs
    .filter((r) => lostEnd(r) || ((r.state === 'done' || r.state === 'error') && at(r) >= from))
    .sort((a, b) => Number(b.state === 'error') - Number(a.state === 'error') || at(b) - at(a))
}

const SOURCE_WORDS: Record<string, string> = {
  dispatch: 'the staff jobs',
  company: 'the team',
  kanban: 'the kanban workers',
  delegation: 'the delegated work',
  chat: 'the chat runs',
  herdr: 'the terminals',
}

export interface Unread {
  what: string
  /** What was thrown or answered, for Details. */
  error: unknown
}

/** Sources that answered, but not in full. A query that failed altogether is the caller's to add. */
export function partlyUnread(office: Office | undefined, runs: RunsDocument | undefined, terminals: { available: boolean; error?: string | null; never_set_up?: boolean } | undefined): Unread[] {
  const out: Unread[] = []
  const add = (what: string, error: string) => {
    if (!out.some((u) => u.what === what)) out.push({ what, error })
  }
  if (office) {
    if (!office.configured && office.can_start === false) add('the team', office.setup_hint ?? 'The company could not be read.')
    else if (office.unread.length) add('the team', `Not read in full: ${office.unread.join(', ')}`)
    else if (office.needs_you === null) add('the team', 'The jobs waiting for you could not be checked.')
    else if (office.record_missing) add('the team', 'The company record is missing.')
  }
  if (terminals && !terminals.available && !terminals.never_set_up) add('the terminals', terminals.error ?? 'Herdr did not answer.')
  for (const s of runs?.sources ?? []) if (!s.available) add(SOURCE_WORDS[s.source] ?? s.source, s.error ?? 'No error message is available.')
  return out
}

const are = (n: number) => (n === 1 ? 'is' : 'are')

/** The page's answer. An unread source is named first, and no all-clear follows it. */
export function teamSentence({ waiting, running, unknown, lost, decisions, unread, now }: { waiting: WaitingItem[]; running: Run[]; unknown: number; lost: number; decisions: number; unread: string[]; now: number }): string {
  const parts: string[] = []
  const complete = unread.length === 0
  if (!complete) parts.push(`Could not read ${unread.join(', ')}.`)
  parts.push(...waitingCounts(waiting).map((words) => `${words}.`))
  if (running.length) {
    parts.push(`${running.length} ${are(running.length)} running${complete ? '' : ' that I can see'}.`)
    const minutes = running.map((r) => runMinutes(r, now))
    if (minutes.every((m): m is number => m != null)) parts.push(`The longest has run ${formatMinutes(Math.max(...minutes))}.`)
  } else if (complete && !unknown) {
    parts.push('No agent is running right now.')
  }
  if (unknown) parts.push(`${unknown} ${unknown === 1 ? 'run has' : 'runs have'} an unknown state.`)
  if (decisions) parts.push(`${decisions} ${decisions === 1 ? 'job needs' : 'jobs need'} your decision on Work.`)
  else if (complete && !waiting.length && !lost && running.length) parts.push('None needs you right now.')
  return parts.join(' ')
}
