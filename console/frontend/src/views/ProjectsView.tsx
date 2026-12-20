import { useMemo, useState } from 'react'
import { GitBranch, LayoutGrid, ShieldCheck } from 'lucide-react'
import { useBoard, usePortfolio } from '../api/queries'
import type { Project, ProjectStatus } from '../api/types'
import { Chip } from '../components/ui/Chip'
import { EmptyState, ErrorState, LoadingState } from '../components/ui/EmptyState'
import { Tabs } from '../components/ui/Tabs'
import { cn } from '../lib/cn'
import { matchesSearch } from '../lib/search'
import { projectTone } from '../lib/status'
import { relativeTime } from '../lib/time'
import { useUi } from '../state/ui'

type Filter = 'all' | ProjectStatus

export function ProjectCard({ project: p, selected, attention, onOpen }: { project: Project; selected: boolean; attention: number; onOpen: () => void }) {
  const tone = projectTone[p.status]
  return (
    <button
      type="button"
      onClick={onOpen}
      data-testid="project-card"
      data-slug={p.slug}
      aria-pressed={selected}
      className={cn(
        'glass group flex h-full w-full flex-col rounded-card p-3.5 text-left transition-[border-color,background-color,transform] duration-150 hover:-translate-y-px hover:border-line-strong hover:bg-white/[0.045]',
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
        {attention > 0 && (
          <span className="rounded-full bg-attention px-1.5 font-mono text-[10px] leading-[16px] font-bold text-white anim-attention" aria-label={`${attention} blocked`}>
            {attention}
          </span>
        )}
        <Chip tone={tone} />
      </div>
      <p className="mt-2 text-[12.5px] leading-relaxed text-fg-2 clamp-2">{p.mission || <span className="text-fg-4">No mission recorded.</span>}</p>
      <p className="mt-1.5 text-[12px] leading-relaxed text-fg-3 clamp-2">{p.state_summary}</p>
      <div className="mt-auto flex items-center gap-3 pt-3 text-[11px] text-fg-3">
        <span className="flex items-center gap-1" title="Autonomy level">
          <ShieldCheck className="size-3" aria-hidden />
          {p.autonomy_level != null ? `L${p.autonomy_level}` : 'L1*'}
        </span>
        {p.git && (
          <span className="flex items-center gap-1 font-mono" title={p.git.dirty ? 'dirty working tree' : 'clean'}>
            <GitBranch className="size-3" aria-hidden />
            {p.git.branch}
            {p.git.dirty && <span className="text-unranked">●</span>}
          </span>
        )}
        {p.next_moves.length > 0 && <span>{p.next_moves.length} next</span>}
        <span className="ml-auto" title={p.last_review ?? 'never reviewed'}>
          {p.last_review ? `reviewed ${relativeTime(p.last_review)}` : 'never reviewed'}
        </span>
      </div>
    </button>
  )
}

export function ProjectsView() {
  const portfolio = usePortfolio()
  const board = useBoard()
  const { selectedProject, selectProject, search } = useUi()
  const [filter, setFilter] = useState<Filter>('all')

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
  const blockedBySlug = useMemo(() => {
    const m = new Map<string, number>()
    for (const t of board.data?.tasks ?? []) if (t.status === 'blocked') m.set(t.board, (m.get(t.board) ?? 0) + 1)
    return m
  }, [board.data])

  if (portfolio.isLoading) return <LoadingState className="p-6" label="Loading portfolio…" />
  if (portfolio.isError) return <ErrorState error={portfolio.error} what="the portfolio" className="m-6" />

  return (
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
              { key: 'all', label: 'All', count: counts.all },
              { key: 'active', label: 'Active', count: counts.active, dotColor: projectTone.active.color },
              { key: 'unranked', label: 'Unranked', count: counts.unranked, dotColor: projectTone.unranked.color },
              { key: 'paused', label: 'Paused', count: counts.paused, dotColor: projectTone.paused.color },
            ]}
          />
        </div>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto p-5">
        {visible.length === 0 ? (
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
                  onOpen={() => selectProject(p.slug)}
                />
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  )
}
