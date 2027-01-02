/**
 * Status → colour/label mapping. One place so Map, cards, chips and the board
 * agree. Colours are CSS variables from src/index.css (@theme).
 */
import type { HerdrState, ProjectStatus, TaskStatus } from '../api/types'

export interface Tone {
  label: string
  /** CSS colour (var()) */
  color: string
  /** Tailwind classes for a chip */
  chip: string
  /** Draws attention (blocked). */
  attention?: boolean
}

export const projectTone: Record<ProjectStatus, Tone> = {
  active: { label: 'active', color: 'var(--color-active)', chip: 'text-active bg-active/10 border-active/30' },
  unranked: { label: 'unranked', color: 'var(--color-unranked)', chip: 'text-unranked bg-unranked/10 border-unranked/30' },
  paused: { label: 'paused', color: 'var(--color-paused)', chip: 'text-fg-2 bg-paused/15 border-paused/40' },
}

export const herdrTone: Record<HerdrState, Tone> = {
  working: { label: 'working', color: 'var(--color-active)', chip: 'text-active bg-active/10 border-active/30' },
  blocked: {
    label: 'blocked',
    color: 'var(--color-attention)',
    chip: 'text-attention bg-attention/15 border-attention/50',
    attention: true,
  },
  done: { label: 'done', color: 'var(--color-done)', chip: 'text-done bg-done/10 border-done/30' },
  idle: { label: 'idle', color: 'var(--color-idle)', chip: 'text-fg-2 bg-idle/15 border-idle/40' },
  unknown: { label: 'unknown', color: 'var(--color-unknown)', chip: 'text-fg-3 bg-unknown/20 border-dashed border-unknown' },
  error: {
    label: 'error',
    color: 'var(--color-attention)',
    chip: 'text-attention bg-attention/15 border-attention/50',
    attention: true,
  },
}

export const lifecycleTone = {
  live: { label: 'live', color: 'var(--color-active)', chip: 'text-active bg-active/10 border-active/30' } as Tone,
  finished: { label: 'finished', color: 'var(--color-fg-4)', chip: 'text-fg-3 bg-tint/[0.03] border-line' } as Tone,
}

export const sessionTone = {
  active: { label: 'active', color: 'var(--color-active)', chip: 'text-active bg-active/10 border-active/30' } as Tone,
  ended: { label: 'ended', color: 'var(--color-idle)', chip: 'text-fg-2 bg-idle/15 border-idle/40' } as Tone,
  running: { label: 'running', color: 'var(--color-running)', chip: 'text-running bg-running/10 border-running/30' } as Tone,
  stopped: { label: 'stopped', color: 'var(--color-idle)', chip: 'text-fg-2 bg-idle/15 border-idle/40' } as Tone,
}

export const taskTone: Record<TaskStatus, Tone> = {
  todo: { label: 'todo', color: 'var(--color-fg-3)', chip: 'text-fg-2 bg-tint/5 border-line-strong' },
  ready: { label: 'ready', color: 'var(--color-ready)', chip: 'text-ready bg-ready/10 border-ready/30' },
  running: { label: 'running', color: 'var(--color-running)', chip: 'text-running bg-running/10 border-running/30' },
  blocked: {
    label: 'blocked',
    color: 'var(--color-attention)',
    chip: 'text-attention bg-attention/15 border-attention/50',
    attention: true,
  },
  review: { label: 'review', color: 'var(--color-review)', chip: 'text-review bg-review/10 border-review/30' },
  done: { label: 'done', color: 'var(--color-done)', chip: 'text-done bg-done/10 border-done/30' },
  scheduled: { label: 'scheduled', color: 'var(--color-fg-3)', chip: 'text-fg-2 bg-tint/5 border-line-strong' },
  triage: { label: 'triage', color: 'var(--color-unranked)', chip: 'text-unranked bg-unranked/10 border-unranked/30' },
  archived: { label: 'archived', color: 'var(--color-fg-4)', chip: 'text-fg-3 bg-tint/[0.03] border-line' },
}

/** Column order on the board; anything else is appended as "other" columns. */
export const BOARD_COLUMNS: TaskStatus[] = ['todo', 'ready', 'running', 'blocked', 'review', 'done']

export function priorityLabel(p: number | null | undefined): string {
  if (p == null) return '—'
  return `P${p}`
}

export const AUTONOMY_NAMES: Record<number, string> = {
  0: 'Observer',
  1: 'Guided Executor',
  2: 'Verified Builder',
  3: 'Supervised Operator',
  4: 'Away-Mode Operator',
  5: 'Break-Glass',
}

/** `unread`: what would say the level was not read, so a missing one has no default. */
export function autonomyLabel(level: number | null | undefined, unread?: boolean): string {
  if (level == null) return unread ? 'autonomy unknown' : 'uncertified (L1 default)'
  return `L${level} · ${AUTONOMY_NAMES[level] ?? 'custom'}`
}
