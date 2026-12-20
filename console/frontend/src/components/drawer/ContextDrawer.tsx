import { useMemo, useState } from 'react'
import { ChevronDown, ChevronRight, FileText, GitBranch, GitCommitHorizontal } from 'lucide-react'
import { usePortfolio, useProject, useProjectContext } from '../../api/queries'
import type { Project, ProjectContext } from '../../api/types'
import { useUi } from '../../state/ui'
import { cn } from '../../lib/cn'
import { autonomyLabel, priorityLabel, projectTone } from '../../lib/status'
import { relativeTime, shortDate } from '../../lib/time'
import { Chip } from '../ui/Chip'
import { Markdown } from '../ui/Markdown'
import { LoadingState, ErrorState, EmptyState } from '../ui/EmptyState'
import { KeyValue, Section, SidePanel } from '../ui/SidePanel'
import { Tabs } from '../ui/Tabs'

type DrawerTab = 'overview' | 'context' | 'git'

/** Right-side project drawer shared by the Map and Projects views. */
export function ContextDrawer() {
  const { selectedProject } = useUi()
  if (!selectedProject) return null
  // Keyed on the slug so the tab state resets whenever another project opens.
  return <ProjectDrawer key={selectedProject} slug={selectedProject} />
}

function ProjectDrawer({ slug }: { slug: string }) {
  const { selectProject } = useUi()
  const portfolio = usePortfolio()
  const [tab, setTab] = useState<DrawerTab>('overview')

  const fromList = useMemo(() => portfolio.data?.projects.find((p) => p.slug === slug) ?? null, [portfolio.data, slug])
  const detail = useProject(slug)
  const project: Project | null = detail.data ?? fromList
  const open = true

  const tone = project ? projectTone[project.status] : null

  return (
    <SidePanel
      open={open}
      onClose={() => selectProject(null)}
      testId="context-drawer"
      title={project?.name ?? slug}
      subtitle={project?.home}
      header={
        project && (
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            {tone && <Chip tone={tone} />}
            <Chip dot={false} className="font-mono">
              {priorityLabel(project.priority)}
            </Chip>
            <Chip dot={false} title="Autonomy level (AUTONOMY.md register)">
              {autonomyLabel(project.autonomy_level)}
            </Chip>
            {project.git && (
              <Chip dot={false} className="font-mono" title={project.git.dirty ? 'Working tree has uncommitted changes' : 'Clean working tree'}>
                <GitBranch className="size-3" aria-hidden />
                {project.git.branch}
                {project.git.dirty && <span className="text-unranked">●</span>}
              </Chip>
            )}
          </div>
        )
      }
    >
      <div className="sticky top-0 z-10 border-b border-line bg-panel/90 px-3 py-2 backdrop-blur">
        <Tabs<DrawerTab>
          label="Project drawer sections"
          value={tab}
          onChange={setTab}
          size="sm"
          items={[
            { key: 'overview', label: 'Overview' },
            { key: 'context', label: 'Context' },
            { key: 'git', label: 'Git' },
          ]}
        />
      </div>

      {!project && detail.isLoading && <LoadingState className="px-4 py-4" />}
      {!project && detail.isError && <ErrorState error={detail.error} what="project" className="m-4" />}

      {project && tab === 'overview' && <OverviewTab project={project} />}
      {project && tab === 'context' && <ContextTab slug={project.slug} />}
      {project && tab === 'git' && <GitTab slug={project.slug} project={project} />}
    </SidePanel>
  )
}

function List({ items, empty, marker }: { items: string[]; empty: string; marker?: 'check' | 'dot' | 'warn' }) {
  if (!items.length) return <p className="text-[12.5px] text-fg-4">{empty}</p>
  return (
    <ul className="space-y-1 text-[12.5px] text-fg-2">
      {items.map((it, i) => (
        <li key={i} className="flex gap-2">
          <span
            aria-hidden
            className={cn(
              'mt-[7px] size-1.5 shrink-0 rounded-full',
              marker === 'warn' ? 'bg-unranked' : marker === 'check' ? 'bg-accent' : 'bg-fg-4',
            )}
          />
          <span className="min-w-0 break-words">{it}</span>
        </li>
      ))}
    </ul>
  )
}

function OverviewTab({ project }: { project: Project }) {
  return (
    <div className="divide-y divide-line anim-fade-up">
      <Section title="Mission">
        <p className="text-[13px] leading-relaxed text-fg">{project.mission || <span className="text-fg-4">No mission recorded in the brief.</span>}</p>
      </Section>
      <Section title="State">
        <p className="text-[12.5px] leading-relaxed text-fg-2">{project.state_summary || <span className="text-fg-4">No state summary.</span>}</p>
      </Section>
      <Section title="Next moves">
        <List items={project.next_moves} empty="No next moves recorded." marker="check" />
      </Section>
      <Section title="Do not assume">
        <List items={project.do_not_assume} empty="Nothing flagged." marker="warn" />
      </Section>
      <Section title="Resume from">
        {project.resume_steps.length ? (
          <ol className="space-y-1 font-mono text-[12px] text-fg-2">
            {project.resume_steps.map((s, i) => (
              <li key={i} className="flex gap-2">
                <span className="w-4 text-right text-fg-4">{i + 1}.</span>
                <span className="truncate">{s}</span>
              </li>
            ))}
          </ol>
        ) : (
          <p className="text-[12.5px] text-fg-4">No resume steps.</p>
        )}
      </Section>
      <Section title="Facts">
        <KeyValue
          rows={[
            ['Priority', priorityLabel(project.priority)],
            ['Status', project.status],
            ['Autonomy', autonomyLabel(project.autonomy_level)],
            ['Last review', project.last_review ? `${shortDate(project.last_review)} · ${relativeTime(project.last_review)}` : 'never'],
            ['Home', project.home, { mono: true }],
            ['Brief', project.brief_path, { mono: true }],
          ]}
        />
      </Section>
    </div>
  )
}

const CONTEXT_SECTIONS: Array<{ key: keyof ProjectContext; title: string; file: string }> = [
  { key: 'current_state_md', title: 'CURRENT_STATE', file: 'docs/CURRENT_STATE.md' },
  { key: 'session_save_md', title: 'SESSION_SAVE', file: 'docs/SESSION_SAVE.md' },
  { key: 'todo_md', title: 'TODO', file: 'docs/TODO.md' },
  { key: 'chronology_tail_md', title: 'Chronology (tail)', file: 'docs/CHRONOLOGY.md' },
  { key: 'brief_md', title: 'Brief', file: 'projects/<slug>.md' },
  { key: 'readme_md', title: 'README', file: 'README.md' },
]

function ContextTab({ slug }: { slug: string }) {
  const ctx = useProjectContext(slug)
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({})

  if (ctx.isLoading) return <LoadingState className="px-4 py-4" label="Reading handoff pack…" />
  if (ctx.isError) return <ErrorState error={ctx.error} what="project context" className="m-4" />
  const data = ctx.data
  if (!data) return null

  const present = CONTEXT_SECTIONS.filter((s) => typeof data[s.key] === 'string' && (data[s.key] as string).trim().length > 0)
  const missing = CONTEXT_SECTIONS.filter((s) => !present.includes(s))

  return (
    <div className="anim-fade-up">
      {present.length === 0 && (
        <EmptyState
          icon={FileText}
          title="No handoff files found"
          detail="This project has no CURRENT_STATE / SESSION_SAVE / TODO / CHRONOLOGY or README on disk yet."
          className="m-4"
        />
      )}
      {present.map((s) => {
        const isCollapsed = collapsed[s.key] ?? false
        return (
          <section key={s.key} className="border-b border-line">
            <button
              type="button"
              aria-expanded={!isCollapsed}
              onClick={() => setCollapsed((c) => ({ ...c, [s.key]: !isCollapsed }))}
              className="flex w-full items-center gap-2 px-4 py-2.5 text-left transition-colors duration-150 hover:bg-white/[0.03]"
            >
              {isCollapsed ? <ChevronRight className="size-3.5 text-fg-3" aria-hidden /> : <ChevronDown className="size-3.5 text-fg-3" aria-hidden />}
              <span className="text-micro text-fg-2">{s.title}</span>
              <span className="ml-auto font-mono text-[10.5px] text-fg-4">{s.file}</span>
            </button>
            {!isCollapsed && (
              <div className="px-4 pb-4">
                <Markdown source={data[s.key] as string} />
              </div>
            )}
          </section>
        )
      })}
      {missing.length > 0 && present.length > 0 && (
        <p className="px-4 py-3 text-[11.5px] text-fg-4">
          Missing on disk: {missing.map((m) => m.file).join(', ')}
        </p>
      )}
    </div>
  )
}

function GitTab({ slug, project }: { slug: string; project: Project }) {
  const ctx = useProjectContext(slug)
  if (ctx.isLoading) return <LoadingState className="px-4 py-4" label="Reading git log…" />
  if (ctx.isError) return <ErrorState error={ctx.error} what="git history" className="m-4" />
  const git = ctx.data?.git ?? null

  if (!git && !project.git) {
    return (
      <EmptyState
        icon={GitBranch}
        title="Not a git repository"
        detail={`No .git found under ${project.home}.`}
        className="m-4"
      />
    )
  }

  const branch = git?.branch ?? project.git?.branch ?? '—'
  const dirty = git?.dirty ?? project.git?.dirty ?? false
  const commits = git?.last_commits ?? []

  return (
    <div className="anim-fade-up">
      <Section title="Working tree">
        <div className="flex items-center gap-2 text-[12.5px]">
          <GitBranch className="size-3.5 text-fg-3" aria-hidden />
          <span className="font-mono text-fg">{branch}</span>
          <Chip dot={false} className={dirty ? 'border-unranked/40 bg-unranked/10 text-unranked' : 'text-active border-active/30 bg-active/10'}>
            {dirty ? 'dirty' : 'clean'}
          </Chip>
          {project.git?.last_commit_at && <span className="ml-auto text-fg-3">last commit {relativeTime(project.git.last_commit_at)}</span>}
        </div>
      </Section>
      <Section title={`Last commits${commits.length ? ` · ${commits.length}` : ''}`}>
        {commits.length === 0 ? (
          <p className="text-[12.5px] text-fg-4">No commits yet.</p>
        ) : (
          <ol className="space-y-1.5">
            {commits.map((c) => (
              <li key={c.hash} className="flex gap-2.5 text-[12.5px]">
                <GitCommitHorizontal className="mt-[3px] size-3.5 shrink-0 text-fg-4" aria-hidden />
                <div className="min-w-0 flex-1">
                  <div className="flex items-baseline gap-2">
                    <span className="font-mono text-[11.5px] text-accent-strong">{c.hash.slice(0, 7)}</span>
                    <span className="text-[11px] text-fg-3" title={c.date}>
                      {relativeTime(c.date)}
                    </span>
                  </div>
                  <div className="break-words text-fg-2">{c.subject}</div>
                </div>
              </li>
            ))}
          </ol>
        )}
      </Section>
    </div>
  )
}
