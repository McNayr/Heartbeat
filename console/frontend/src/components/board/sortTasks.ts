import type { BoardTask, TaskStatus } from '../../api/types'
import { parseTs } from '../../lib/time'

export const SORT_KEYS = ['title', 'status', 'priority', 'assignee', 'board', 'updated'] as const
export type SortKey = (typeof SORT_KEYS)[number]
export type SortDir = 'asc' | 'desc'

/** A sorted copy. A card missing the sorted value goes last in both directions; ties go by priority, then newest. */
export function sortTasks(tasks: BoardTask[], key: SortKey, dir: SortDir, statusOrder: TaskStatus[]): BoardTask[] {
  const value = (t: BoardTask): string | number | null => {
    if (key === 'updated') return parseTs(t.updated_at)
    if (key === 'status') {
      const at = statusOrder.indexOf(t.status)
      return at < 0 ? statusOrder.length : at
    }
    return t[key]
  }
  const sign = dir === 'asc' ? 1 : -1
  return [...tasks].sort((a, b) => {
    const x = value(a)
    const y = value(b)
    if (x !== y) {
      if (x == null) return 1
      if (y == null) return -1
      const order = typeof x === 'number' && typeof y === 'number' ? x - y : String(x).localeCompare(String(y))
      if (order !== 0) return sign * order
    }
    return a.priority - b.priority || (parseTs(b.updated_at) ?? 0) - (parseTs(a.updated_at) ?? 0)
  })
}
