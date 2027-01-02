import { useMemo, useState } from 'react'
import { ChevronDown, ChevronRight, FileText, GitBranch, GitCommitHorizontal } from 'lucide-react'
import { usePortfolio, useProject, useProjectContext } from '../../api/queries'
import type { Project, ProjectContext } from '../../api/types'
import { useUi } from '../../state/ui'
import { cn } from '../../lib/cn'
import { projectUnread, statusUnknownTone, type ProjectUnread } from '../../lib/projectUnread'
import { autonomyLabel, priorityLabel, projectTone } from '../../lib/status'
import { relativeTime, shortDate } from '../../lib/time'
import { PORTFOLIO_OLD_MS } from '../shell/boardUnread'
import { Freshness, useReadingOld } from '../page/Freshness'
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
  // The record read later wins: the list is polled, but it can have failed since before this project was read.
  const listIsNewer = fromList != null && (!detail.data || portfolio.dataUpdatedAt >= detail.dataUpdatedAt)
  const project: Project | null = listIsNewer ? fromList : (detail.data ?? null)
  // The warning follows the source of the record on screen.
  const shown = listIsNewer ? portfolio : detail
  const open = true

  // Unread sources come from the record on screen; an older server's project record names none, so the list's stand.
  const errors = listIsNewer ? portfolio.data?.errors : (detail.data?.errors ?? portfolio.data?.errors)
  const unread = project ? projectUnread(project, errors) : null
  const home = project?.home && unread?.unconfirmed ? `${project.home} (unconfirmed)` : project?.home
  const tone = project ? (unread?.registry ? statusUnknownTone : projectTone[project.status]) : null
  const whyUnread = [...new Set([unread?.registry, unread?.autonomy, unread?.brief].filter(Boolean))]

  return (
    <SidePanel
      open={open}
      onClose={() => selectProject(null)}
      testId="context-drawer"
      title={project?.name ?? slug}
      subtitle={home}
      header={
        project && (
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            {tone && <Chip tone={tone} />}
            <Chip dot={false} className="font-mono">
              {unread?.registry ? 'priority unknown' : priorityLabel(project.priority)}
            </Chip>
            <Chip dot={false} title="Autonomy level (AUTONOMY.md register)">
              {autonomyLabel(project.autonomy_level, !!unread?.autonomy)}
            </Chip>
            {project.git && (
              <Chip
                dot={false}
                className="font-mono"
                title={project.git.dirty === null ? 'Clean or dirty unknown: git status could not be read' : project.git.dirty ? 'Working tree has uncommitted changes' : 'Clean working tree'}
              >
                <GitBranch className="size-3" aria-hidden />
                {project.git.branch}
                {project.git.dirty && <span className="text-unranked">●</span>}
                {project.git.dirty === null && <span className="text-fg-3">· clean or dirty unknown</span>}
                {unread?.unconfirmed && <span className="text-unranked">· unconfirmed</span>}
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
      {!project && !detail.isError && detail.fetchStatus === 'paused' && (
        <EmptyState icon={FileText} tone="warn" title="Project unknown" detail="This project has not been read. It cannot be read while the browser is offline." className="m-4" />
      )}

      {/* Over every tab: the header shows the record on all of them. */}
      {project && <Unrefreshed read={shown} what={listIsNewer ? 'the project list' : 'this project'} received={shown.dataUpdatedAt} limit={PORTFOLIO_OLD_MS} />}
      {whyUnread.length > 0 && (
        <p role="status" data-testid="drawer-unread" className="px-4 pt-3 text-[12px] text-unranked">
          Could not read {whyUnread.join('; ')}.
        </p>
      )}
      {unread && project && tab === 'overview' && <OverviewTab project={project} unread={unread} />}
      {unread?.unconfirmed && tab !== 'overview' && (
        <p className="px-4 pt-3 text-[12px] text-unranked">Unconfirmed: without the brief, this may be another folder.</p>
      )}
      {project && tab === 'context' && <ContextTab slug={project.slug} folderUnread={!!unread?.folder} />}
      {project && tab === 'git' && <GitTab slug={project.slug} project={project} folderUnread={!!unread?.folder} />}
    </SidePanel>
  )
}

/** One line over what stays on screen when it could not be read again or, given `received`, has grown old. */
function Unrefreshed({ read, what, received, limit, old }: { read: { isError: boolean; fetchStatus: string }; what: string; received?: number; limit?: number; old?: boolean }) {
  return (
    <div className="px-4 pt-3 empty:hidden">
      <Freshness at={null} failed={read.isError} paused={read.fetchStatus === 'paused'} received={received} limit={limit} old={old} what={what} nameWhenOld quiet />
    </div>
  )
}

/** The notes and commits: one judgment of their age, for the warning line and for what may be called empty. */
function useContextReading(slug: string) {
  const ctx = useProjectContext(slug)
  const { old } = useReadingOld(ctx.dataUpdatedAt, { limit: PORTFOLIO_OLD_MS, paused: ctx.fetchStatus === 'paused' })
  return { ctx, old, notCurrent: ctx.isError || old }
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

function OverviewTab({ project, unread }: { project: Project; unread: ProjectUnread }) {
  // What the brief holds is unknown, not empty, when the brief was not read.
  const none = (text: string) => (unread.brief ? 'Unknown: the brief could not be read.' : text)
  return (
    <div className="divide-y divide-line anim-fade-up">
      <Section title="Mission">
        <p className="text-[13px] leading-relaxed text-fg">{project.mission || <span className="text-fg-4">{none('No mission recorded in the brief.')}</span>}</p>
      </Section>
      <Section title="State">
        <p className="text-[12.5px] leading-relaxed text-fg-2">{project.state_summary || <span className="text-fg-4">{none('No state summary.')}</span>}</p>
      </Section>
      <Section title="Next moves">
        <List items={project.next_moves} empty={none('No next moves recorded.')} marker="check" />
      </Section>
      <Section title="Do not assume">
        <List items={project.do_not_assume} empty={none('Nothing flagged.')} marker="warn" />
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
          <p className="text-[12.5px] text-fg-4">{none('No resume steps.')}</p>
        )}
      </Section>
      <Section title="Facts">
        <KeyValue
          rows={[
            ['Priority', unread.registry ? 'unknown' : priorityLabel(project.priority)],
            ['Status', unread.registry ? 'unknown' : project.status],
            ['Autonomy', autonomyLabel(project.autonomy_level, !!unread.autonomy)],
            ['Last review', project.last_review ? `${shortDate(project.last_review)} · ${relativeTime(project.last_review)}` : unread.brief ? 'unknown' : 'never'],
            ['Home', project.home ? `${project.home}${unread.unconfirmed ? ' (unconfirmed)' : ''}` : unread.folder ? 'unknown' : '', { mono: true }],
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

function ContextTab({ slug, folderUnread }: { slug: string; folderUnread: boolean }) {
  const { ctx, old, notCurrent } = useContextReading(slug)
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({})

  if (ctx.isLoading) return <LoadingState className="px-4 py-4" label="Reading handoff pack…" />
  const data = ctx.data
  // A failed refresh keeps the notes: the error takes the tab only when they were never read.
  if (!data) {
    if (ctx.isError) return <ErrorState error={ctx.error} what="project context" className="m-4" />
    return ctx.fetchStatus === 'paused' ? <EmptyState icon={FileText} tone="warn" title="Project notes unknown" detail="They cannot be read while the browser is offline." className="m-4" /> : null
  }

  const present = CONTEXT_SECTIONS.filter((s) => typeof data[s.key] === 'string' && (data[s.key] as string).trim().length > 0)
  const missing = CONTEXT_SECTIONS.filter((s) => !present.includes(s))

  return (
    <div className="anim-fade-up">
      <Unrefreshed read={ctx} what="the project notes" old={old} />
      {present.length === 0 && (folderUnread || notCurrent) && (
        <EmptyState icon={FileText} tone="warn" title="Project notes unknown" detail={folderUnread ? 'The project folder is not known, so its notes were not all looked for.' : 'The last reading had none, and it is not current.'} className="m-4" />
      )}
      {present.length === 0 && !folderUnread && !notCurrent && (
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
              className="flex w-full items-center gap-2 px-4 py-2.5 text-left transition-colors duration-150 hover:bg-tint/[0.03]"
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
          {folderUnread ? 'Unknown whether on disk' : 'Missing on disk'}: {missing.map((m) => m.file).join(', ')}
        </p>
      )}
    </div>
  )
}

function GitTab({ slug, project, folderUnread }: { slug: string; project: Project; folderUnread: boolean }) {
  const { ctx, old, notCurrent } = useContextReading(slug)
  if (ctx.isLoading) return <LoadingState className="px-4 py-4" label="Reading git log…" />
  if (!ctx.data && ctx.isError) return <ErrorState error={ctx.error} what="git history" className="m-4" />
  const git = ctx.data?.git ?? null

  if (!git && !project.git && (folderUnread || notCurrent || !ctx.data)) {
    return <EmptyState icon={GitBranch} tone="warn" title="Change history unknown" detail={folderUnread ? 'The project folder is not known.' : 'It could not be read just now.'} className="m-4" />
  }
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
  // A null from the notes is a failed read: the project record does not fill it in.
  const dirty = git ? git.dirty : (project.git?.dirty ?? null)
  const commits = git?.last_commits ?? null

  return (
    <div className="anim-fade-up">
      {ctx.data && <Unrefreshed read={ctx} what="the change history" old={old} />}
      <Section title="Working tree">
        <div className="flex items-center gap-2 text-[12.5px]">
          <GitBranch className="size-3.5 text-fg-3" aria-hidden />
          <span className="font-mono text-fg">{branch}</span>
          <Chip dot={false} className={dirty === null ? 'text-fg-3' : dirty ? 'border-unranked/40 bg-unranked/10 text-unranked' : 'text-active border-active/30 bg-active/10'}>
            {dirty === null ? 'unknown' : dirty ? 'dirty' : 'clean'}
          </Chip>
          {project.git?.last_commit_at && <span className="ml-auto text-fg-3">last commit {relativeTime(project.git.last_commit_at)}</span>}
        </div>
        {dirty === null && <p className="mt-1.5 text-[12.5px] text-fg-4">Clean or dirty unknown: git status could not be read.</p>}
      </Section>
      <Section title={`Last commits${commits?.length ? ` · ${commits.length}` : ''}`}>
        {!commits?.length ? (
          <p className="text-[12.5px] text-fg-4">
            {git && git.last_commits === null ? 'Commits unknown: git log could not be read.' : notCurrent || !commits ? 'Commits unknown.' : 'No commits yet.'}
          </p>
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
