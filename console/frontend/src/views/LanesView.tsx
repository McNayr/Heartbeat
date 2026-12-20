import { useId, useMemo, useState, type ReactNode } from 'react'
import { TriangleAlert, Waypoints } from 'lucide-react'
import type { Lane, LanesResponse, UnmatchedSpace } from '../api/types'
import { LaneRow } from '../components/lanes/LaneRow'
import { laneSections, orList, plural, useLaneActions, useLanes } from '../components/lanes/lanes'
import { EmptyState, ErrorState, LoadingState } from '../components/ui/EmptyState'
import { cn } from '../lib/cn'
import { absoluteTime, relativeTime } from '../lib/time'

function LaneSection({ id, title, count, about, attention = false, aside, children }: { id: string; title: string; count: number; about?: string; attention?: boolean; aside?: ReactNode; children: ReactNode }) {
  const headingId = useId()
  return (
    <section
      data-testid="lanes-section"
      data-section={id}
      aria-labelledby={headingId}
      className={cn('rounded-panel border border-line bg-white/[0.015] px-2 pt-2.5 pb-2', attention && 'border-attention/40 bg-attention/[0.04]')}
    >
      <header className="flex items-center gap-2 px-2 pb-1.5">
        {attention && <span className="size-2 rounded-full bg-attention anim-pulse" aria-hidden />}
        <h2 id={headingId} className={cn('text-micro', attention ? 'text-attention' : 'text-fg-2')}>
          {title}
        </h2>
        <span className="font-mono text-[11px] text-fg-3">{count}</span>
        {about && <span className="hidden truncate text-[11px] text-fg-4 md:inline">{about}</span>}
        {aside && <span className="ml-auto text-fg-2">{aside}</span>}
      </header>
      {children}
    </section>
  )
}

function ErrorNotes({ errors }: { errors: string[] }) {
  return (
    <div data-testid="lanes-errors" role="status" className="glass rounded-panel border-unranked/30 px-4 py-2.5">
      <p className="flex items-center gap-2 text-[12px] font-medium text-unranked">
        <TriangleAlert className="size-3.5" aria-hidden />
        Some sources had problems, so the lanes below may be incomplete
      </p>
      <ul className="mt-1 space-y-0.5 pl-5.5 font-mono text-[11.5px] leading-relaxed text-fg-3">
        {errors.map((e, i) => (
          <li key={i}>{e}</li>
        ))}
      </ul>
    </div>
  )
}

function UnmatchedSpaces({ spaces }: { spaces: UnmatchedSpace[] }) {
  return (
    <LaneSection id="unmatched" title="Spaces with no lane" count={spaces.length} about="Herdr spaces whose name matches no lane">
      <ul className="flex flex-wrap gap-1.5 px-2">
        {spaces.map((s, i) => (
          <li key={s.id ?? `${s.name}-${i}`} data-testid="unmatched-space" className="flex items-center gap-2 rounded-md border border-line bg-white/[0.02] px-2.5 py-1 text-[12px]" title={s.id ? `Herdr space ${s.id}` : undefined}>
            <span data-testid="space-name" className="font-medium text-fg-2">
              {s.name}
            </span>
            <span data-testid="space-terminals" className="font-mono text-[11px] text-fg-4">
              {s.terminals.length ? plural(s.terminals.length, 'terminal') : 'no terminals'}
            </span>
            {s.candidates.length > 0 && (
              <span data-testid="space-candidates" className="text-[11px] text-unranked">
                could be {orList(s.candidates)}
              </span>
            )}
          </li>
        ))}
      </ul>
      <p className="px-2 pt-2 text-[11.5px] leading-relaxed text-fg-3">
        To tie a space to its lane, ask the orchestrator in Chat to pin it, for example “pin {spaces[0]?.name ?? 'Game mode'} to &lt;lane&gt;” (it runs{' '}
        <span className="font-mono text-[11px]">scripts/lanes.py pin &lt;lane&gt; &lt;space&gt;</span>).
      </p>
    </LaneSection>
  )
}

function Header({ data, shown, needs, working }: { data?: LanesResponse; shown: number; needs: number; working: number }) {
  return (
    <div className="flex items-center gap-3 border-b border-line px-5 py-2.5">
      <h1 className="text-[14px] font-semibold tracking-[-0.01em] text-fg">Lanes</h1>
      {data && (
        <span className="text-[12px] text-fg-3">
          <span data-testid="lanes-count-shown">{plural(shown, 'lane')}</span> ·{' '}
          <span data-testid="lanes-count-needs" className={cn(needs > 0 && 'font-medium text-attention')}>
            {needs === 1 ? '1 needs you' : `${needs} need you`}
          </span>{' '}
          · <span data-testid="lanes-count-working">{working} working</span>
        </span>
      )}
      {data && (
        <span className="ml-auto text-[11px] text-fg-4" title={absoluteTime(data.generated_at)}>
          snapshot {relativeTime(data.generated_at)}
        </span>
      )}
    </div>
  )
}

export function LanesView() {
  const lanes = useLanes()
  const data = lanes.data
  const sections = useMemo(() => laneSections(data?.lanes ?? []), [data])
  const [quietOpen, setQuietOpen] = useState(false)
  const actions = useLaneActions()

  const shown = sections.needsYou.length + sections.active.length + sections.other.length
  const working = [...sections.active, ...sections.other].filter((l) => l.state === 'working').length
  const header = <Header data={data} shown={shown} needs={sections.needsYou.length} working={working} />
  const rows = (list: Lane[]) => (
    <ul className="space-y-0.5">
      {list.map((l) => (
        <LaneRow
          key={l.lane}
          lane={l}
          pending={actions.pending[l.lane] ?? false}
          starting={actions.starting[l.lane] ?? false}
          outcome={actions.outcomes[l.lane]}
          onResume={(opts) => void actions.run(l.lane, opts)}
        />
      ))}
    </ul>
  )

  if (lanes.isLoading || lanes.isError || !data) {
    return (
      <section aria-label="Lanes view" className="flex size-full flex-col">
        {header}
        {lanes.isLoading && <LoadingState className="p-6" label="Reading lanes…" />}
        {lanes.isError && <ErrorState error={lanes.error} what="lanes" className="m-6" />}
      </section>
    )
  }

  return (
    <section aria-label="Lanes view" className="flex size-full flex-col">
      {header}
      <div className="min-h-0 flex-1 overflow-y-auto p-4">
        <div className="flex flex-col gap-4 anim-fade-up">
          {data.errors.length > 0 && <ErrorNotes errors={data.errors} />}
          {data.lanes.length === 0 && (
            <EmptyState
              icon={Waypoints}
              title="No lanes yet"
              detail="Lanes come from the Heartbeat portfolio (one per project) and the hermes-bag checkpoints; neither listed any. The notes above say why."
              hint="cd $HEARTBEAT_HOME/hermes-bag && python -m hermes_bag.cli prime"
            />
          )}
          {sections.needsYou.length > 0 && (
            <LaneSection id="needs-you" title="Needs you" count={sections.needsYou.length} about="an agent is blocked or stopped with an error" attention>
              {rows(sections.needsYou)}
            </LaneSection>
          )}
          {sections.active.length > 0 && (
            <LaneSection id="lanes" title="Lanes" count={sections.active.length} about="by portfolio priority; side lanes under their project">
              {rows(sections.active)}
            </LaneSection>
          )}
          {sections.other.length > 0 && (
            <LaneSection id="other" title="Other lanes" count={sections.other.length} about="checkpoints that belong to no Heartbeat project">
              {rows(sections.other)}
            </LaneSection>
          )}
          {sections.quiet.length > 0 && (
            <LaneSection
              id="quiet"
              title="Quiet"
              count={sections.quiet.length}
              about="no space, checkpoint, open card or job"
              aside={
                <button
                  type="button"
                  aria-expanded={quietOpen}
                  onClick={() => setQuietOpen((o) => !o)}
                  className="rounded-md border border-line-strong bg-white/5 px-2 py-0.5 text-[11.5px] transition-colors duration-150 hover:border-accent/50"
                >
                  {quietOpen ? 'Hide quiet lanes' : `Show ${sections.quiet.length} quiet lanes`}
                </button>
              }
            >
              {quietOpen ? (
                rows(sections.quiet)
              ) : (
                <p data-testid="quiet-names" className="px-2 text-[12px] leading-relaxed text-fg-3">
                  {sections.quiet.map((l) => l.name).join(', ')}
                </p>
              )}
            </LaneSection>
          )}
          {data.spaces_unmatched.length > 0 && <UnmatchedSpaces spaces={data.spaces_unmatched} />}
        </div>
      </div>
    </section>
  )
}
