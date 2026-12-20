/** State chip for an Antigravity (agy) conversation, shared by the Agents list and the detail panel. */
import type { AntigravitySession } from '../../api/types'
import { sessionTone, type Tone } from '../../lib/status'

const RUN_STATUSES = new Set(['running', 'busy', 'canceling'])

type AgyState = Pick<AntigravitySession, 'active' | 'killed' | 'status'>

/** active > killed > a run status nothing backs any more ("stale") > agy's own status (idle, unspecified, …). */
export function agyTone(s: AgyState): Tone {
  if (s.active) return sessionTone.active
  if (s.killed) return { ...sessionTone.stopped, label: 'killed' }
  if (RUN_STATUSES.has(s.status)) return { ...sessionTone.stopped, label: 'stale' }
  return { ...sessionTone.ended, label: s.status || 'unknown' }
}

export function agyStateTitle(s: AgyState): string {
  if (s.active) return `Active: a live agy process runs it, or agy reports ${s.status} within the last 10 minutes`
  if (s.killed) return 'agy marked this conversation killed'
  if (RUN_STATUSES.has(s.status)) return `agy's store still says ${s.status}, but nothing changed in the last 10 minutes and no agy process runs it`
  return `agy status: ${s.status || 'unknown'}`
}
