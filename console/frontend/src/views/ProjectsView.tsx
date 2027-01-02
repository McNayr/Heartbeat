import { useMemo } from 'react'
import { GitBranch, LayoutGrid, ShieldCheck } from 'lucide-react'
import { KEEP_READING, useBoard, usePortfolio } from '../api/queries'
import type { Project, ProjectStatus } from '../api/types'
import { UnreadBoards } from '../components/board/UnreadBoards'
import { FirstRead } from '../components/page/FirstRead'
import { useReadingOld } from '../components/page/Freshness'
import { Problem } from '../components/page/Problem'
import { BLOCKED_UNKNOWN, PORTFOLIO_OLD_MS, blockedAtLeast, blockedByProject, projectCardsUnknown, unreadBoards } from '../components/shell/boardUnread'
import { Chip } from '../components/ui/Chip'
import { EmptyState } from '../components/ui/EmptyState'
import { Tabs } from '../components/ui/Tabs'
import { cn } from '../lib/cn'
import { matchesSearch } from '../lib/search'
import { projectTone } from '../lib/status'
import { relativeTime } from '../lib/time'
import { useUrlParam } from '../lib/urlState'
import { useUi } from '../state/ui'

type Filter = 'all' | ProjectStatus
const FILTERS: readonly Filter[] = ['all', 'active', 'unranked', 'paused']

/** What of the projects could not be read, over what is still shown. */
export function UnreadProjects({ errors, className }: { errors: string[]; className?: string }) {
  if (!errors.length) return null
  return (
    <div role="status" data-testid="unread-projects" className={cn('glass max-w-[520px] rounded-panel border-unranked/30 px-4 py-3 text-[12.5px] text-fg-2', className)}>
      <p className="font-semibold text-fg">Some of what is shown about the projects is unknown.</p>
      <p className="mt-0.5">Could not read {errors.join('; ')}.</p>
    </div>
  )
}

export function ProjectCard({
  project: p,
  selected,
  attention,
  unknown = false,
  errors = [],
  onOpen,
}: {
  project: Project
  selected: boolean
  attention: number
  unknown?: boolean
  errors?: string[]
  onOpen: () => void
}) {
  // PROJECTS.md holds the status, AUTONOMY.md the level, the brief the texts and the name the level is listed under:
  // unread, none of them has a default.
  const statusUnknown = errors.some((e) => e.startsWith('PROJECTS.md:'))
  const briefUnread = errors.some((e) => e.startsWith(`projects/${p.brief_path.split('/').pop()}:`))
  const levelSource = errors.some((e) => e.startsWith('AUTONOMY.md:')) ? 'AUTONOMY.md' : briefUnread ? 'the brief' : null
  const levelUnread = p.autonomy_level == null ? levelSource : null
  const tone = statusUnknown ? { ...projectTone.unranked, label: 'status unknown' } : projectTone[p.status]
  return (
    <button
      type="button"
      onClick={onOpen}
      data-testid="project-card"
      data-slug={p.slug}
      aria-pressed={selected}
      className={cn(
        'glass group flex h-full w-full flex-col rounded-card p-3.5 text-left transition-[border-color,background-color,transform] duration-150 hover:-translate-y-px hover:border-line-strong hover:bg-tint/[0.045]',
        selected && 'border-accent/60 bg-accent-soft',
        p.status === 'paused' && 'opacity-70',
      )}
    >
      <div className="flex items-center gap-2">
        <span
          className="flex size-7 shrink-0 items-center justify-center rounded-full border font-mono text-[11px] font-semibold"
          style={{ borderColor: tone.color, color: tone.color, background: `color-mix(in srgb, ${tone.color} 10%, transparent)` }}
          aria-hidden
        >
          {p.priority != null ? p.priority : p.status === 'paused' ? '⏸' : '?'}
        </span>
        <h3 className="min-w-0 flex-1 truncate text-[13.5px] font-semibold tracking-[-0.01em] text-fg">{p.name}</h3>
        {attention > 0 ? (
          <span
            className="rounded-full bg-attention px-1.5 font-mono text-[10px] leading-[16px] font-bold text-on-attention anim-attention"
            aria-label={unknown ? blockedAtLeast(attention) : `${attention} blocked`}
            title={unknown ? blockedAtLeast(attention) : undefined}
          >
            {attention}
            {unknown && '+'}
          </span>
        ) : (
          unknown && (
            <span className="rounded-full border border-unranked px-1.5 font-mono text-[10px] leading-[16px] font-bold text-unranked" aria-label={BLOCKED_UNKNOWN} title={BLOCKED_UNKNOWN}>
              ?
            </span>
          )
        )}
        <Chip tone={tone} />
      </div>
      <p className="mt-2 text-[12.5px] leading-relaxed text-fg-2 clamp-2">
        {p.mission || <span className="text-fg-4">{briefUnread ? 'Mission unknown: the brief could not be read.' : 'No mission recorded.'}</span>}
      </p>
      <p className="mt-1.5 text-[12px] leading-relaxed text-fg-3 clamp-2">{p.state_summary}</p>
      <div className="mt-auto flex items-center gap-3 pt-3 text-[11px] text-fg-3">
        <span className="flex items-center gap-1" title={levelUnread ? `Autonomy level unknown: ${levelUnread} could not be read` : 'Autonomy level'}>
          <ShieldCheck className="size-3" aria-hidden />
          {p.autonomy_level != null ? `L${p.autonomy_level}` : levelUnread ? 'L?' : 'L1*'}
        </span>
        {p.git && (
          <span className="flex items-center gap-1 font-mono" title={p.git.dirty === null ? 'clean or dirty unknown: git status could not be read' : p.git.dirty ? 'dirty working tree' : 'clean'}>
            <GitBranch className="size-3" aria-hidden />
            {p.git.branch}
            {p.git.dirty && <span className="text-unranked">●</span>}
            {p.git.dirty === null && <span>· clean or dirty unknown</span>}
          </span>
        )}
        {p.next_moves.length > 0 && <span>{p.next_moves.length} next</span>}
        <span className="ml-auto" title={p.last_review ?? (briefUnread ? 'review unknown' : 'never reviewed')}>
          {p.last_review ? `reviewed ${relativeTime(p.last_review)}` : briefUnread ? 'review unknown' : 'never reviewed'}
        </span>
      </div>
    </button>
  )
}

export function ProjectsView() {
  const portfolio = usePortfolio()
  const board = useBoard()
  const age = useReadingOld(portfolio.dataUpdatedAt, { limit: PORTFOLIO_OLD_MS, paused: portfolio.fetchStatus === 'paused' })
  const boardAge = useReadingOld(board.dataUpdatedAt, { paused: board.fetchStatus === 'paused' })
  // A failed, old or paused reading is not what is there now: its zeros say nothing.
  const notCurrent = portfolio.isError || age.old
  // A list that could not be read is empty in the answer and unknown in fact.
  const listUnread = portfolio.data?.available === false
  const errors = portfolio.data?.errors ?? []
  // Without PROJECTS.md no status is known; without it or a brief, a filter or a search may miss a project.
  const statusUnknown = errors.some((e) => e.startsWith('PROJECTS.md:'))
  const mayMiss = statusUnknown || errors.some((e) => e.startsWith('projects/'))
  const count = (n: number) => (notCurrent || listUnread ? n || null : n)
  const statusCount = (n: number) => (statusUnknown ? null : count(n))
  const { selectedProject, selectProject, search } = useUi()
  const [filter, setFilter] = useUrlParam<Filter>('filter', 'all', FILTERS)

  const projects = useMemo(() => portfolio.data?.projects ?? [], [portfolio.data])
  const counts = useMemo(
    () => ({
      all: projects.length,
      active: projects.filter((p) => p.status === 'active').length,
      unranked: projects.filter((p) => p.status === 'unranked').length,
      paused: projects.filter((p) => p.status === 'paused').length,
    }),
    [projects],
  )
  const visible = useMemo(
    () => projects.filter((p) => (filter === 'all' || p.status === filter) && matchesSearch(p, search)),
    [projects, filter, search],
  )
  const blockedBySlug = useMemo(() => blockedByProject(board.data?.tasks ?? []), [board.data])
  const unknown = projectCardsUnknown(board, boardAge.old)

  const page = (
    <section aria-label="Projects view" className="flex size-full flex-col">
      <div className="flex items-center gap-3 border-b border-line px-5 py-2.5">
        <h1 className="text-[14px] font-semibold tracking-[-0.01em] text-fg">Projects</h1>
        <span className="text-[12px] text-fg-3">sorted by priority</span>
        <div className="ml-auto">
          <Tabs<Filter>
            label="Filter by status"
            size="sm"
            value={filter}
            onChange={setFilter}
            items={[
              { key: 'all', label: 'All', count: count(counts.all) },
              { key: 'active', label: 'Active', count: statusCount(counts.active), dotColor: projectTone.active.color },
              { key: 'unranked', label: 'Unranked', count: statusCount(counts.unranked), dotColor: projectTone.unranked.color },
              { key: 'paused', label: 'Paused', count: statusCount(counts.paused), dotColor: projectTone.paused.color },
            ]}
          />
        </div>
      </div>
      {board.isError && !board.data && (
        <div className="px-5 pt-3">
          <Problem what="Could not read the cards." error={board.error} onRetry={() => board.refetch(KEEP_READING)} />
        </div>
      )}
      <UnreadBoards boards={unreadBoards(board.data)} className="mx-5 mt-3" />
      {!listUnread && <UnreadProjects errors={errors} className="mx-5 mt-3" />}
      <div className="min-h-0 flex-1 overflow-y-auto p-5">
        {!portfolio.data && portfolio.fetchStatus === 'paused' ? (
          <EmptyState icon={LayoutGrid} tone="warn" title="Projects unknown" detail="The projects have not been read. They cannot be read while the browser is offline." />
        ) : listUnread ? (
          <EmptyState icon={LayoutGrid} tone="warn" title="Projects unknown" detail={`The project list could not be read: ${errors.join('; ')}.`} />
        ) : visible.length === 0 && mayMiss ? (
          <EmptyState icon={LayoutGrid} tone="warn" title="Projects unknown" detail="Not all of the projects could be read, so one may be missing here." />
        ) : projects.length === 0 && notCurrent ? (
          <EmptyState icon={LayoutGrid} tone="warn" title="Projects unknown" detail="The last reading of the projects listed none, and it is not current." />
        ) : visible.length === 0 && notCurrent && !search ? (
          <EmptyState icon={LayoutGrid} tone="warn" title="Projects unknown" detail="The last reading listed none in this filter, and it is not current." />
        ) : visible.length === 0 ? (
          <EmptyState
            icon={LayoutGrid}
            title={search ? `No projects match “${search}”` : 'No projects in this filter'}
            detail={search ? 'Search looks at name, slug, mission, state and status.' : undefined}
          />
        ) : (
          <ul className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4" data-testid="project-grid">
            {visible.map((p) => (
              <li key={p.slug} className="min-h-[150px]">
                <ProjectCard
                  project={p}
                  selected={selectedProject === p.slug}
                  attention={blockedBySlug.get(p.slug) ?? 0}
                  unknown={unknown}
                  errors={errors}
                  onOpen={() => selectProject(p.slug)}
                />
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  )
  // Offline, the page keeps its header and filters, and says there itself that nothing was read.
  if (!portfolio.data) return <FirstRead read={portfolio} what="the portfolio" label="Loading portfolio…" page offline={page} />
  return page
}
