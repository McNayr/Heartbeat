import type { BoardTask, TaskStatus } from '../api/types'
import { BOARD_COLUMNS } from './status'

/** Group tasks by status (always includes the six canonical columns),
 *  sorted by priority then most-recently updated. */
export function groupTasks(tasks: BoardTask[]): Map<TaskStatus, BoardTask[]> {
  const m = new Map<TaskStatus, BoardTask[]>()
  for (const s of BOARD_COLUMNS) m.set(s, [])
  for (const t of tasks) {
    if (!m.has(t.status)) m.set(t.status, [])
    m.get(t.status)!.push(t)
  }
  for (const list of m.values()) {
    list.sort((a, b) => a.priority - b.priority || (Date.parse(b.updated_at ?? '') || 0) - (Date.parse(a.updated_at ?? '') || 0))
  }
  return m
}
