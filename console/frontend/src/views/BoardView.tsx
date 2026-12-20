import { useMemo } from 'react'
import { Kanban, UserRound } from 'lucide-react'
import { useBoard } from '../api/queries'
import type { BoardTask, TaskStatus } from '../api/types'
import { Chip } from '../components/ui/Chip'
import { EmptyState, ErrorState, LoadingState } from '../components/ui/EmptyState'
import { cn } from '../lib/cn'
import { groupTasks } from '../lib/board'
import { BOARD_COLUMNS, taskTone } from '../lib/status'
import { absoluteTime, relativeTime } from '../lib/time'
import { useUi } from '../state/ui'

function TaskCard({ task: t, boardName }: { task: BoardTask; boardName: string }) {
  const tone = taskTone[t.status] ?? taskTone.todo
  return (
    <article
      data-testid="task-card"
      data-status={t.status}
      className={cn(
        'glass rounded-card p-3 transition-[border-color,background-color] duration-150 hover:border-line-strong hover:bg-white/[0.045]',
        tone.attention && 'border-attention/40',
      )}
      aria-label={`${t.title} (${t.status})`}
    >
      <div className="flex items-start gap-2">
        <h3 className="min-w-0 flex-1 text-[13px] leading-snug font-medium text-fg">{t.title}</h3>
        <span
          className={cn(
            'shrink-0 rounded-[4px] border px-1 font-mono text-[10px] leading-[16px]',
            t.priority === 0 ? 'border-attention/40 text-attention' : t.priority === 1 ? 'border-unranked/40 text-unranked' : 'border-line-strong text-fg-3',
          )}
          title={`priority ${t.priority}`}
        >
          P{t.priority}
        </span>
      </div>
      {t.summary && <p className="mt-1.5 text-[12px] leading-relaxed text-fg-3 clamp-2">{t.summary}</p>}
      <div className="mt-2.5 flex items-center gap-2 text-[11px] text-fg-3">
        <span className="flex min-w-0 items-center gap-1 truncate" title={t.assignee ? `assignee: ${t.assignee}` : 'unassigned'}>
          <UserRound className="size-3 shrink-0" aria-hidden />
          <span className={cn('truncate', !t.assignee && 'text-fg-4')}>{t.assignee ?? 'unassigned'}</span>
        </span>
        <span className="ml-auto flex shrink-0 items-center gap-2">
          <span className="font-mono text-[10.5px] text-fg-4" title={boardName}>
            {t.board}
          </span>
          <span className="font-mono text-[10.5px]" title={absoluteTime(t.updated_at)}>
            {relativeTime(t.updated_at)}
          </span>
        </span>
      </div>
    </article>
  )
}

export function BoardView() {
  const board = useBoard()
  const { search } = useUi()
  const needle = search.trim().toLowerCase()

  const boardNames = useMemo(() => new Map((board.data?.boards ?? []).map((b) => [b.slug, b.name])), [board.data])
  const tasks = useMemo(
    () =>
      (board.data?.tasks ?? []).filter(
        (t) => !needle || [t.title, t.summary ?? '', t.assignee ?? '', t.board, t.status, t.id].some((v) => v.toLowerCase().includes(needle)),
      ),
    [board.data, needle],
  )
  const groups = useMemo(() => groupTasks(tasks), [tasks])
  const extraColumns = [...groups.keys()].filter((k) => !BOARD_COLUMNS.includes(k))
  const columns: TaskStatus[] = [...BOARD_COLUMNS, ...extraColumns]

  if (board.isLoading) return <LoadingState className="p-6" label="Reading kanban…" />
  if (board.isError) return <ErrorState error={board.error} what="the board" className="m-6" />
  const data = board.data
  if (!data) return null
  if (!data.available) {
    return (
      <EmptyState
        icon={Kanban}
        tone="warn"
        title="Kanban board unavailable"
        detail={data.error ?? 'Could not read ~/.hermes/kanban.db.'}
        hint="hermes kanban boards list"
        className="m-6"
      />
    )
  }

  const total = data.tasks.length

  return (
    <section aria-label="Board view" className="flex size-full flex-col">
      <div className="flex items-center gap-3 border-b border-line px-5 py-2.5">
        <h1 className="text-[14px] font-semibold tracking-[-0.01em] text-fg">Board</h1>
        <span className="text-[12px] text-fg-3">
          {tasks.length === total ? `${total} tasks` : `${tasks.length} of ${total} tasks`} · {data.boards.length} board{data.boards.length === 1 ? '' : 's'}
        </span>
        <span className="ml-auto text-[11px] text-fg-4">read-only · changes go through the orchestrator</span>
      </div>
      {total === 0 ? (
        <EmptyState icon={Kanban} title="Board is empty" detail="No cards yet. The orchestrator creates cards when it dispatches work." className="m-6" />
      ) : (
        <div className="min-h-0 flex-1 overflow-x-auto overflow-y-hidden">
          <div className="flex h-full min-w-max gap-3 p-4" data-testid="board-columns">
            {columns.map((status) => {
              const list = groups.get(status) ?? []
              const tone = taskTone[status] ?? taskTone.todo
              const extra = !BOARD_COLUMNS.includes(status)
              return (
                <section
                  key={status}
                  data-testid="board-column"
                  data-status={status}
                  aria-label={`${status} column, ${list.length} tasks`}
                  className={cn(
                    'flex h-full w-[260px] shrink-0 flex-col rounded-panel border border-line bg-white/[0.015]',
                    tone.attention && list.length > 0 && 'border-attention/40 bg-attention/[0.04]',
                    extra && 'opacity-80',
                  )}
                >
                  <header className="flex items-center gap-2 px-3 py-2.5">
                    <span className={cn('size-2 rounded-full', tone.attention && list.length > 0 && 'anim-pulse')} style={{ background: tone.color }} aria-hidden />
                    <h2 className={cn('text-[12px] font-semibold tracking-[0.04em] uppercase', tone.attention && list.length > 0 ? 'text-attention' : 'text-fg-2')}>{status}</h2>
                    <span className="ml-auto font-mono text-[11px] text-fg-3" data-testid="column-count">
                      {list.length}
                    </span>
                  </header>
                  <div className="min-h-0 flex-1 space-y-2 overflow-y-auto px-2 pb-2">
                    {list.length === 0 ? (
                      <p className="px-1 py-3 text-center text-[11.5px] text-fg-4">empty</p>
                    ) : (
                      list.map((t) => <TaskCard key={t.id} task={t} boardName={boardNames.get(t.board) ?? t.board} />)
                    )}
                  </div>
                  {tone.attention && list.length > 0 && (
                    <footer className="px-3 pb-2">
                      <Chip tone={tone}>needs attention</Chip>
                    </footer>
                  )}
                </section>
              )
            })}
          </div>
        </div>
      )}
    </section>
  )
}
