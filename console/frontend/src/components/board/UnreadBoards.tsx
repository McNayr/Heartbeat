import { TriangleAlert } from 'lucide-react'
import type { BoardResponse } from '../../api/types'
import { cn } from '../../lib/cn'
import { NAMED_BOARDS } from '../shell/boardUnread'

/** Names each board the server could not read and what to do, so its cards are not taken for gone. */
export function UnreadBoards({ boards, className }: { boards: BoardResponse['boards']; className?: string }) {
  if (!boards.length) return null
  const checks: string[] = []
  const single = boards.filter((b) => b.slug !== NAMED_BOARDS).length
  if (single) checks.push(single === 1 ? "that board's kanban.db file" : "those boards' kanban.db files")
  // "the boards folder" is the server's name for it, though the reason in the line above may not use it
  // (a permission error says only "permission denied")
  if (boards.some((b) => b.slug === NAMED_BOARDS)) checks.push('the boards folder (kanban/boards in your Hermes home)')
  return (
    <div
      role="alert"
      className={cn('max-h-40 shrink-0 overflow-y-auto rounded-panel border border-unranked/50 bg-unranked/10 px-3 py-2 text-[12px] text-unranked', className)}
    >
      <ul className="space-y-1 break-words">
        {boards.map((b) => {
          const folder = b.slug === NAMED_BOARDS // stands for a folder, not for one board
          return (
            <li key={b.slug} className="flex items-start gap-1.5">
              <TriangleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden />
              <span>
                <strong className="font-semibold">{folder ? 'The named boards' : `The ${b.name} board`} could not be read</strong>
                {b.reason ? ` (${b.reason})` : ''}. {folder ? 'Their' : 'Its'} cards are not shown.
              </span>
            </li>
          )
        })}
      </ul>
      <p className="mt-1.5">
        The page checks again by itself. If this stays, run <code className="font-mono">hermes kanban boards list</code> and check{' '}
        {checks.join(' and ')}.
      </p>
    </div>
  )
}
