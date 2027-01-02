import { ArrowDown, ArrowUp } from 'lucide-react'
import type { BoardTask } from '../../api/types'
import { BOARD_COLUMNS, taskTone } from '../../lib/status'
import { absoluteTime, parseTs, relativeTime } from '../../lib/time'
import { Chip } from '../ui/Chip'
import { SORT_KEYS, sortTasks, type SortDir, type SortKey } from './sortTasks'

const HEADINGS: Record<SortKey, string> = { title: 'Title', status: 'Status', priority: 'Priority', assignee: 'Assignee', board: 'Board', updated: 'Updated' }

interface TaskListProps {
  tasks: BoardTask[]
  sort: SortKey
  dir: SortDir
  onSort: (key: SortKey) => void
}

/** The same cards as the columns, one row each, sortable by any heading. */
export function TaskList({ tasks, sort, dir, onSort }: TaskListProps) {
  const Arrow = dir === 'asc' ? ArrowUp : ArrowDown
  return (
    <div className="glass overflow-x-auto rounded-panel">
      <table className="w-full border-collapse text-[12px]" aria-label="Board cards">
        <thead>
          <tr className="text-left text-[11px] text-fg-3">
            {SORT_KEYS.map((key) => (
              <th key={key} aria-sort={sort === key ? (dir === 'asc' ? 'ascending' : 'descending') : undefined} className="px-3 py-2 font-medium">
                <button type="button" onClick={() => onSort(key)} className="inline-flex items-center gap-1 hover:text-fg">
                  {HEADINGS[key]}
                  {sort === key && <Arrow className="size-3" aria-hidden />}
                </button>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {sortTasks(tasks, sort, dir, BOARD_COLUMNS).map((t) => (
            <tr key={`${t.board}/${t.id}`} data-testid="task-row" data-status={t.status} className="border-t border-line hover:bg-tint/[0.03]">
              <td className="max-w-[420px] px-3 py-1.5">
                <span data-testid="task-title" className="block truncate text-fg" title={t.summary ?? t.title}>
                  {t.title}
                </span>
              </td>
              <td className="px-3 py-1.5">
                <Chip tone={taskTone[t.status] ?? taskTone.todo}>{t.status}</Chip>
              </td>
              <td className="px-3 py-1.5 font-mono text-fg-2">P{t.priority}</td>
              <td className={t.assignee ? 'px-3 py-1.5 text-fg-2' : 'px-3 py-1.5 text-fg-4'}>{t.assignee ?? 'unassigned'}</td>
              <td className="px-3 py-1.5 font-mono text-[11px] text-fg-3">{t.board}</td>
              <td className="px-3 py-1.5 font-mono text-[11px] text-fg-3" title={parseTs(t.updated_at) == null ? undefined : absoluteTime(t.updated_at)}>
                {parseTs(t.updated_at) == null ? 'n/a' : relativeTime(t.updated_at)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {tasks.length === 0 && <p className="px-3 py-3 text-center text-[12px] text-fg-4">No cards match the search.</p>}
    </div>
  )
}
