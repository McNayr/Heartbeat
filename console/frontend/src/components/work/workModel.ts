/**
 * What the Work page counts. Each job is counted once, matched by job name, in this order: your decision, blocked,
 * waiting to be checked, being built. Blocked, waiting and building come from /api/board; your decisions from
 * /api/office. A job that is over (its `follow_up`) waits for nobody and is in none of those.
 */
import type { BoardResponse, BoardTask, Office } from '../../api/types'
import { parseTs } from '../../lib/time'
import { hasEnded, isHisToReview } from '../office/office'

export const ROW_LIMIT = 5

/** A job of yours to review that no one escalated, so the verdict list above does not hold it. */
export interface OwnReview {
  job: string
  who: string
  task: string | null
}

export interface WorkGroups {
  /** Job names whose verdict is yours: escalated to you, or nobody but you reviews them. */
  decisions: string[]
  own: OwnReview[]
  blocked: BoardTask[]
  waiting: BoardTask[]
  building: BoardTask[]
  /** Sent back with no `follow_up`: neither blocked nor waiting to be checked. A later job under the next name gives
   * one, by the name only, so the Board still shows that card in Review (board_jobs.py). */
  sentBack: number
  /** Closed with no verdict and nothing after it: not done, and nobody is checking it. */
  closed: BoardTask[]
  /** What says whether these still wait could not be read. */
  unsure: BoardTask[]
}

/** A staff job's card is `dispatch:<job name>`; any other card is only itself. */
export const jobName = (task: BoardTask): string | null => (task.id.startsWith('dispatch:') ? task.id.slice('dispatch:'.length) : null)

/** Never `title`: it can be the text the plain-title rule rejected. */
export const workTitle = (task: BoardTask): string => task.plain_title || (task.assignee ? `Job for ${task.assignee}` : 'Unassigned job')

/** A staff card's summary is "<project> · <what it waits for>" (board_jobs.py). A kanban summary is free text: null. */
export function jobPhrase(task: BoardTask): string | null {
  if (task.source !== 'dispatch' || !task.summary) return null
  return task.summary.split(' · ').at(-1) ?? null
}

const changed = (task: BoardTask) => parseTs(task.updated_at)
const newestFirst = (a: BoardTask, b: BoardTask) => (changed(b) ?? 0) - (changed(a) ?? 0)
/** A card with no time goes last: it is not known to be old. */
const oldestFirst = (a: BoardTask, b: BoardTask) => (changed(a) ?? Infinity) - (changed(b) ?? Infinity)

export function groupWork(board: BoardResponse | undefined, office: Office | undefined): WorkGroups {
  const escalated = new Set((office?.needs_you ?? []).map((item) => item.job))
  const own = new Map<string, OwnReview>()
  for (const person of office?.staff ?? []) {
    const job = person.job
    if (job && hasEnded(job) && isHisToReview(job) && !escalated.has(job.name)) own.set(job.name, { job: job.name, who: person.name, task: job.task })
  }
  const decisions = new Set([...escalated, ...own.keys()])

  const seen = new Set<string>()
  const tasks = (board?.tasks ?? []).filter((task) => {
    const name = jobName(task)
    const key = name ?? `${task.board}/${task.id}`
    if (seen.has(key) || (name && decisions.has(name))) return false
    seen.add(key)
    return true
  })
  const waits = tasks.filter((t) => !t.follow_up)
  const review = waits.filter((t) => t.status === 'review')
  const sentBack = review.filter((t) => jobPhrase(t)?.startsWith('Sent back'))
  return {
    decisions: [...decisions],
    own: [...own.values()],
    blocked: waits.filter((t) => t.status === 'blocked' || t.status === 'triage').sort(oldestFirst),
    waiting: review.filter((t) => !sentBack.includes(t)).sort(oldestFirst),
    building: tasks.filter((t) => t.status === 'running').sort(newestFirst),
    sentBack: sentBack.length,
    closed: tasks.filter((t) => t.follow_up === 'closed_unreviewed').sort(newestFirst),
    unsure: tasks.filter((t) => t.follow_up === 'unknown').sort(oldestFirst),
  }
}

/** The jobs could not be read at all, so there is nothing to list. */
export function boardUnread(board: BoardResponse): boolean {
  if (board.available || board.tasks.length > 0) return false
  return !!board.error || board.boards.some((b) => b.tasks === null)
}

/** What was not read, when some of it was; [] means the reading is complete. */
export function boardGaps(board: BoardResponse): string[] {
  const boards = board.boards.filter((b) => b.tasks === null).map((b) => `${b.name}: ${b.reason ?? 'could not be read'}`)
  // `kanban:` notes repeat the unread boards
  const notes = (board.errors ?? []).filter((note) => !boards.length || !note.startsWith('kanban: '))
  return [...boards, ...notes]
}

/** Every decision of yours was looked for. No company yet means there are none. */
export function decisionsRead(office: Office): boolean {
  if (!office.configured) return office.can_start !== false
  return Array.isArray(office.needs_you) && office.unread.length === 0
}
