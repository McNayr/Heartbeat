import { useMemo } from 'react'
import { Kanban, UserRound } from 'lucide-react'
import { useSearchParams } from 'react-router'
import { useBoard } from '../api/queries'
import type { BoardTask, TaskStatus } from '../api/types'
import { ReadErrors } from '../components/board/ReadErrors'
import { UnreadBoards } from '../components/board/UnreadBoards'
import { TaskList } from '../components/board/TaskList'
import { BOARD_VIEWS, ViewToggle, type BoardViewMode } from '../components/board/ViewToggle'
import { SORT_KEYS, type SortKey } from '../components/board/sortTasks'
import { PageHeader } from '../components/chrome/PageHeader'
import { Freshness, useReadingOld } from '../components/page/Freshness'
import { OfflineLine } from '../components/page/OfflineLine'
import { useUrlPatch } from '../lib/urlState'
import { Chip } from '../components/ui/Chip'
import { EmptyState, ErrorState, LoadingState } from '../components/ui/EmptyState'
import { cn } from '../lib/cn'
import { groupTasks } from '../lib/board'
import { MASTER_CONTROL } from '../lib/names'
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
        'glass rounded-card p-3 transition-[border-color,background-color] duration-150 hover:border-line-strong hover:bg-tint/[0.045]',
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
      <div className="mt-2.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-fg-3">
        <span className="flex max-w-full shrink-0 items-center gap-1" title={t.assignee ? `assignee: ${t.assignee}` : 'unassigned'}>
          <UserRound className="size-3 shrink-0" aria-hidden />
          <span className={cn('min-w-0 break-words', !t.assignee && 'text-fg-4')}>{t.assignee ?? 'unassigned'}</span>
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
  const age = useReadingOld(board.dataUpdatedAt, { paused: board.fetchStatus === 'paused' })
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

  // Layout and sort live in the URL, so a reload or a link lands in the same list.
  const [params] = useSearchParams()
  const patch = useUrlPatch()
  const view = BOARD_VIEWS.find((v) => v === params.get('view')) ?? 'columns'
  const sort = SORT_KEYS.find((k) => k === params.get('sort')) ?? 'priority'
  const dir = params.get('dir') === 'desc' ? 'desc' : 'asc'
  const setView = (next: BoardViewMode) => patch({ view: next === 'columns' ? null : next })
  const setSort = (key: SortKey) => patch({ sort: key === 'priority' ? null : key, dir: key === sort && dir === 'asc' ? 'desc' : null })

  if (board.isLoading) return <LoadingState className="p-6" label="Reading kanban…" />
  const data = board.data
  // A failed refresh keeps the cards: the error takes the page only when the board was never read.
  if (!data) {
    if (board.isError) return <ErrorState error={board.error} what="the board" className="m-6" />
    return board.fetchStatus === 'paused' ? <OfflineLine className="p-6" /> : null
  }
  const freshness = (quiet: boolean) => (
    <Freshness
      at={data.generated_at}
      received={board.dataUpdatedAt}
      failed={board.isError}
      paused={board.fetchStatus === 'paused'}
      old={age.old}
      quiet={quiet}
      onRetry={() => void board.refetch()}
    />
  )
  const unread = data.boards.filter((b) => b.tasks === null)
  // UnreadBoards words the `kanban:` notes itself
  const errors = data.errors?.filter((note) => !note.startsWith('kanban: '))
  if (!data.available && unread.length > 0) {
    return (
      <>
        <div className="mx-6 mt-3">{freshness(true)}</div>
        <ReadErrors errors={errors} className="mx-6 mt-6" />
        <UnreadBoards boards={unread} className="mx-6 mt-6" />
      </>
    )
  }
  if (!data.available) {
    // No board named and no error: the server found none. An error means something is there that it could not read.
    const none = data.boards.length === 0 && !data.error
    const current = !board.isError && !age.old
    return (
      <>
        <div className="mx-6 mt-3">{freshness(true)}</div>
        <ReadErrors errors={errors} className="mx-6 mt-6" />
        {!none ? (
          <EmptyState
            icon={Kanban}
            tone="warn"
            title="Kanban board unavailable"
            detail={data.error ?? 'Could not read ~/.hermes/kanban.db.'}
            hint="hermes kanban boards list"
            className="m-6"
          />
        ) : current ? (
          <EmptyState
            icon={Kanban}
            title="No kanban board set up yet"
            detail="The board is optional and comes with Hermes. To set one up, ask your AI agent to follow step 4, Hermes, in Heartbeat’s SETUP.md."
            className="m-6"
          />
        ) : (
          <EmptyState
            icon={Kanban}
            tone="warn"
            title="No kanban board in the last reading"
            detail="That reading is not current, so it does not say whether there is a board now."
            className="m-6"
          />
        )}
      </>
    )
  }

  const total = data.tasks.length
  const read = data.boards.length - unread.length
  // An old board with no cards does not say there are none now.
  const unknown = (board.isError || age.old) && total === 0
  const partly = unread.length > 0 || (errors?.length ?? 0) > 0
  const incomplete = unknown || partly
  const why = !board.isError && !partly ? 'The last reading had no cards, and it is old, so this is not known to be an empty board.' : 'Something could not be read, so this is not an empty board.'

  return (
    <section aria-label="Board view" className="flex size-full flex-col">
      <PageHeader
        title="Board"
        meta={`${unknown ? 'tasks unknown' : tasks.length === total ? `${total} tasks` : `${tasks.length} of ${total} tasks`} · ${read} board${read === 1 ? '' : 's'}${unread.length > 0 ? ` · ${unread.length} could not be read` : ''}`}
        actions={
          <>
            <span className="text-[11px] text-fg-4">read-only · changes go through {MASTER_CONTROL}</span>
            <ViewToggle value={view} onChange={setView} />
          </>
        }
      />
      <div className="px-5 pt-2">{freshness(false)}</div>
      <UnreadBoards boards={unread} className="mx-4 mt-3" />
      <ReadErrors errors={errors} className="mx-4 mt-3" />
      {total === 0 ? (
        incomplete ? (
          <EmptyState icon={Kanban} tone="warn" title="No cards could be shown" detail={why} className="m-6" />
        ) : (
          <EmptyState icon={Kanban} title="Board is empty" detail={`No cards yet. ${MASTER_CONTROL} creates cards when it dispatches work.`} className="m-6" />
        )
      ) : view === 'list' ? (
        <div className="min-h-0 flex-1 overflow-y-auto p-4">
          <TaskList tasks={tasks} sort={sort} dir={dir} onSort={setSort} />
        </div>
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
                    'flex h-full w-[260px] shrink-0 flex-col rounded-panel border border-line bg-tint/[0.015]',
                    tone.attention && list.length > 0 && 'border-attention/40 bg-attention/[0.04]',
                    extra && 'opacity-80',
                  )}
                >
                  <header className="flex items-center gap-2 px-3 py-2.5">
                    <span className={cn('size-2 rounded-full', tone.attention && list.length > 0 && 'anim-pulse')} style={{ background: tone.color }} aria-hidden />
                    <h2 className={cn('text-[12px] font-semibold label-caps', tone.attention && list.length > 0 ? 'text-attention' : 'text-fg-2')}>{status}</h2>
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
