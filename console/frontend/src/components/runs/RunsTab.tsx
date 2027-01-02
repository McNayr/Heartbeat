/**
 * All runs: every staff job, kanban worker, delegation, chat run and pane in one list, each with a bar on one shared
 * clock and a warning when a working run has gone silent. Filters and the open record are in the URL.
 */
import { AlertTriangle, ListTree } from 'lucide-react'
import { useNavigate, useSearchParams } from 'react-router'
import { KEEP_READING, useOffice } from '../../api/queries'
import { cn } from '../../lib/cn'
import { herdrTone } from '../../lib/status'
import { useFirstReadError } from '../../lib/keptError'
import { absoluteTime, parseTs, relativeTime } from '../../lib/time'
import { useUrlParam, useUrlPatch } from '../../lib/urlState'
import { useUi } from '../../state/ui'
import { useChatState } from '../chat/chatState'
import { chiefOfStaff } from '../office/office'
import { ReportViewer } from '../office/ReportViewer'
import { Freshness, useReadingOld } from '../page/Freshness'
import { OfflineLine } from '../page/OfflineLine'
import { Chip } from '../ui/Chip'
import { EmptyState, ErrorState, LoadingState } from '../ui/EmptyState'
import { RunRecord } from './RunRecord'
import { barFor, isStalled, openTarget, RANGES, SOURCE_LABEL, STALL_COVERAGE, whoName, windowStart, type Range, type Run, type RunState } from './runsModel'
import { useRuns } from './useRuns'

type SourceFilter = 'all' | Run['source']
type StateFilter = 'all' | 'stalled' | RunState
const SOURCES: readonly SourceFilter[] = ['all', 'dispatch', 'kanban', 'delegation', 'chat', 'herdr']
const STATES: readonly StateFilter[] = ['all', 'stalled', 'blocked', 'working', 'idle', 'done', 'error', 'unknown']
const RANGE_LABEL: Record<Range, string> = { '1h': 'Last hour', '6h': 'Last 6 hours', '24h': 'Last 24 hours', all: 'Everything' }

const BAR: Record<RunState, string> = {
  working: 'bg-active',
  blocked: 'bg-attention',
  error: 'bg-attention',
  done: 'bg-done',
  idle: 'bg-idle',
  unknown: 'bg-unknown',
}
const GRID = { gridTemplateColumns: 'minmax(0,1.2fr) 190px minmax(160px,1fr)' }

const age = (ms: number) => (ms < 3_600_000 ? `${Math.floor(ms / 60_000)}m` : `${Math.floor(ms / 3_600_000)}h`)

function tick(t: number, span: number): string {
  const d = new Date(t)
  const time = d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })
  return span > 86_400_000 ? `${d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })} ${time}` : time
}

function Filter<T extends string>({ label, value, options, name, onChange }: { label: string; value: T; options: readonly T[]; name: (v: T) => string; onChange: (v: T) => void }) {
  return (
    <label className="flex items-center gap-1.5 text-[12px] text-fg-3">
      {label}
      <select value={value} onChange={(e) => onChange(e.target.value as T)} className="rounded-md border border-line-strong bg-elevated px-1.5 py-0.5 text-[12px] text-fg">
        {options.map((o) => (
          <option key={o} value={o}>
            {name(o)}
          </option>
        ))}
      </select>
    </label>
  )
}

function RunRow({ run, who, from, now, onOpen }: { run: Run; who: string; from: number; now: number; onOpen: () => void }) {
  const stalled = isStalled(run, now)
  const bar = barFor(run, from, now)
  const last = parseTs(run.last_activity_at)
  const started = run.since ? `started ${relativeTime(run.since, now)}` : 'started n/a'
  return (
    <li>
      <button
        type="button"
        data-testid="run-row"
        data-id={run.id}
        onClick={onOpen}
        style={GRID}
        className={cn(
          'grid w-full items-center gap-3 rounded-md border border-transparent px-3 py-2 text-left transition-colors duration-150 hover:border-line hover:bg-tint/[0.035]',
          stalled && 'border-unranked/40 bg-unranked/10',
        )}
      >
        <span className="min-w-0">
          <span className="flex min-w-0 items-center gap-2">
            <span className="min-w-0 truncate text-[13px] font-medium text-fg">{who}</span>
            <Chip dot={false} className="shrink-0 font-mono">
              {SOURCE_LABEL[run.source]}
            </Chip>
            <Chip tone={herdrTone[run.state]} pulse={run.state === 'working'} />
          </span>
          <span className="block truncate text-[12px] text-fg-3" title={run.what}>
            {run.what || 'n/a'}
          </span>
          {stalled && last != null && (
            <span className="flex items-center gap-1 text-[11.5px] font-medium text-unranked">
              <AlertTriangle className="size-3" aria-hidden />
              Stalled: no activity for {age(now - last)}
            </span>
          )}
        </span>
        <span className="font-mono text-[11px] text-fg-3">
          <span className="block" title={absoluteTime(run.since)}>
            {started}
          </span>
          <span className="block" title={absoluteTime(run.last_activity_at)}>
            {run.activity_tracked === false ? 'last recorded change' : 'active'} {run.last_activity_at ? relativeTime(run.last_activity_at, now) : 'n/a'}
          </span>
        </span>
        <span className="relative block h-2.5 rounded-full bg-tint/5">
          {bar ? (
            <span
              data-testid="run-bar"
              title={bar.clipped ? 'Started before this clock begins' : undefined}
              className={cn('absolute inset-y-0 min-w-[3px] rounded-full', stalled ? 'bg-unranked' : BAR[run.state], !bar.clipped && 'border-l border-fg-3')}
              style={{ left: `${bar.left}%`, width: `${bar.width}%` }}
            />
          ) : (
            <span className="absolute inset-0 flex items-center justify-center text-[10px] text-fg-4">{run.since ? 'earlier' : 'n/a'}</span>
          )}
        </span>
      </button>
    </li>
  )
}

export function RunsTab({ search }: { search: string }) {
  const runs = useRuns()
  const office = useOffice()
  const chat = useChatState()
  const navigate = useNavigate()
  const patch = useUrlPatch()
  const [params] = useSearchParams()
  const { selectAgent } = useUi()
  const [source, setSource] = useUrlParam<SourceFilter>('source', 'all', SOURCES)
  const [state, setState] = useUrlParam<StateFilter>('state', 'all', STATES)
  const [range, setRange] = useUrlParam<Range>('range', '6h', RANGES)
  const recordId = params.get('record')
  const age = useReadingOld(runs.dataUpdatedAt, { paused: runs.fetchStatus === 'paused' })

  const failed = useFirstReadError(runs)

  const data = runs.data
  if (!data) {
    if (failed) return <ErrorState error={failed} what="agent runs" />
    return runs.fetchStatus === 'paused' ? <OfflineLine /> : <LoadingState label="Reading every run…" />
  }

  // The server's clock, so ages match the snapshot they came from.
  const now = parseTs(data.generated_at) ?? Date.now()
  const chief = office.data?.configured ? (chiefOfStaff(office.data)?.name ?? null) : null
  const all = data.runs
  const stalled = all.filter((r) => isStalled(r, now)).length
  const shown = all.filter(
    (r) =>
      (source === 'all' || r.source === source) &&
      (state === 'all' || (state === 'stalled' ? isStalled(r, now) : r.state === state)) &&
      (!search || [whoName(r, chief), r.what, SOURCE_LABEL[r.source], r.state].some((v) => v.toLowerCase().includes(search))),
  )
  const from = windowStart(range, shown, now)
  const unread = data.sources.filter((s) => !s.available)
  // An old list with nothing in it does not say that nothing runs now.
  const unknown = (runs.isError || age.old) && all.length === 0

  const openRun = (run: Run) => {
    const target = openTarget(run)
    switch (target.type) {
      case 'terminal':
        close()
        return selectAgent({ source: 'herdr', id: target.id })
      case 'hermes':
        close()
        return selectAgent({ source: 'hermes', id: target.session })
      case 'chat':
        chat.openChat(target.session)
        return void navigate('/chat')
      case 'activity':
        return void navigate(`/activity?session=${encodeURIComponent(target.session)}`)
      default:
        selectAgent(null)
        return patch({ record: run.id, agent: null })
    }
  }
  const close = () => patch({ record: null })
  const record = recordId ? all.find((r) => r.id === recordId) : undefined
  const recordTarget = record ? openTarget(record) : null

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-4">
        <Filter<SourceFilter> label="Source" value={source} options={SOURCES} name={(v) => (v === 'all' ? 'All sources' : SOURCE_LABEL[v])} onChange={setSource} />
        <Filter<StateFilter> label="State" value={state} options={STATES} name={(v) => (v === 'all' ? 'All states' : v)} onChange={setState} />
        <Filter<Range> label="Clock" value={range} options={RANGES} name={(v) => RANGE_LABEL[v]} onChange={setRange} />
        {!unknown && (
          <span className="ml-auto text-[12px] text-fg-3">
            {shown.length} of {all.length} runs
          </span>
        )}
      </div>

      <Freshness
        at={data.generated_at}
        received={runs.dataUpdatedAt}
        failed={runs.isError}
        paused={runs.fetchStatus === 'paused'}
        old={age.old}
        onRetry={() => runs.refetch(KEEP_READING)}
      />
      {unread.length > 0 && (
        <ul data-testid="runs-unread" className="rounded-md border border-unranked/30 px-3 py-2 text-[12px] text-fg-2">
          {unread.map((s) => (
            <li key={s.source}>
              Could not fully read {s.source}: {s.error ?? 'n/a'}
            </li>
          ))}
        </ul>
      )}
      <p className="text-[12px] text-fg-3">{STALL_COVERAGE}</p>
      {stalled > 0 && (
        <button
          type="button"
          data-testid="stalled-banner"
          onClick={() => setState('stalled')}
          className="flex items-center gap-2 rounded-md border border-unranked/40 bg-unranked/10 px-3 py-1.5 text-[12.5px] font-medium text-unranked"
        >
          <AlertTriangle className="size-3.5" aria-hidden />
          {stalled === 1 ? '1 run looks stalled' : `${stalled} runs look stalled`}
        </button>
      )}

      {shown.length === 0 ? (
        unknown ? (
          <EmptyState icon={ListTree} tone="warn" title="Runs unknown" detail={runs.isError ? 'The last reading had none, but it could not be refreshed.' : 'The last reading had none, and it is old.'} />
        ) : all.length === 0 ? (
          <EmptyState icon={ListTree} title="No runs" detail={unread.length ? 'Nothing was found in the sources that could be read.' : 'Nothing is running, ended recently or is waiting for a verdict.'} />
        ) : (
          <EmptyState icon={ListTree} title="No runs match" detail={state === 'stalled' ? STALL_COVERAGE : 'Change the filters or the search to see the other runs.'} />
        )
      ) : (
        <div>
          <div className="grid gap-3 px-3 pb-1 text-micro text-fg-4" style={GRID} aria-hidden>
            <span>run</span>
            <span>times</span>
            <span className="flex justify-between">
              <span>{tick(from, now - from)}</span>
              <span>{tick(from + (now - from) / 2, now - from)}</span>
              <span>now</span>
            </span>
          </div>
          <ul className="space-y-0.5">
            {shown.map((r) => (
              <RunRow key={r.id} run={r} who={whoName(r, chief)} from={from} now={now} onOpen={() => openRun(r)} />
            ))}
          </ul>
        </div>
      )}

      {record && recordTarget?.type === 'report' && <ReportViewer job={recordTarget.job} onClose={close} />}
      {record && recordTarget?.type !== 'report' && <RunRecord run={record} who={whoName(record, chief)} now={now} onClose={close} />}
      {recordId && !record && (
        <p role="status" className="text-[12px] text-fg-3">
          The run in this link is no longer listed.{' '}
          <button type="button" onClick={close} className="text-accent-strong hover:underline">
            Dismiss
          </button>
        </p>
      )}
    </div>
  )
}
