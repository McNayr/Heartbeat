/**
 * The decisions, with their filters. The filters live in the address (`who`, `kind`, `project`). The search is the top
 * bar's, so both boxes hold the same words (and `q` in the address). Each row opens its ledger record, and its job's
 * report where the job is still there.
 */
import { KEEP_READING } from '../../api/queries'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { cn } from '../../lib/cn'
import { useFirstReadError } from '../../lib/keptError'
import { absoluteTime, relativeTime } from '../../lib/time'
import { useUrlPatch } from '../../lib/urlState'
import { useUi } from '../../state/ui'
import { plural } from '../chat/toolNames'
import { Freshness, useReadingOld } from '../page/Freshness'
import { OfflineLine } from '../page/OfflineLine'
import { Problem } from '../page/Problem'
import { LoadingState } from '../ui/EmptyState'
import { notThere, useDecisions, type Decision, type DecisionsDocument } from './api'

const PAGE = 50
/** The route's own cap. */
const MOST = 2000

const BUTTON = 'rounded-md border border-line px-2.5 py-1 text-[12px] text-fg-2 hover:text-fg'

/** An old verdict row does not say who reviewed; other kinds of row are not reviews. */
const VERDICTS = ['accept', 'rework', 'override', 'escalated']
const ATTENTION = ['rework', 'escalated', 'denied', 'returned']
const nobody = (kind: string) => (VERDICTS.includes(kind) ? 'Reviewer not recorded' : 'Who not recorded')

function Filter({ label, value, all, options, onChange }: { label: string; value: string; all: string; options: [string, string][]; onChange: (v: string) => void }) {
  // a value from the address that nothing offers still shows as chosen
  const offered = value && !options.some(([v]) => v === value) ? [...options, [value, value] as [string, string]] : options
  return (
    <label className="flex items-center gap-1.5 text-[12px] text-fg-3">
      {label}
      <select value={value} onChange={(e) => onChange(e.target.value)} className="max-w-[220px] rounded-md border border-line bg-elevated px-2 py-1 text-[12px] text-fg">
        <option value="">{all}</option>
        {offered.map(([v, text]) => (
          <option key={v} value={v}>
            {text}
          </option>
        ))}
      </select>
    </label>
  )
}

function Row({ row }: { row: Decision }) {
  const [params] = useSearchParams()
  const iso = row.at == null ? null : new Date(row.at * 1000).toISOString()
  const reportOf = (job: string) => {
    const next = new URLSearchParams(params)
    next.set('job', job)
    next.set('report', '1')
    return { search: `?${next.toString()}` }
  }
  return (
    <li data-testid="decision" data-kind={row.kind} className="border-t border-line px-5 py-3">
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
        <span className={cn('text-[12.5px] font-semibold', ATTENTION.includes(row.kind) ? 'text-attention' : 'text-fg')}>{row.label}</span>
        <span className={cn('text-[12.5px]', row.who ? 'text-fg-2' : 'text-fg-3')}>{row.who ? `by ${row.who.name}` : nobody(row.kind)}</span>
        {row.kind === 'moved_up' && <span className="text-[12.5px] text-fg-2">to {row.to ?? 'n/a'}</span>}
        <span className="ml-auto text-[11px] text-fg-3">
          {iso ? (
            <time dateTime={iso} title={absoluteTime(iso)}>
              {relativeTime(iso)}
            </time>
          ) : (
            'time n/a'
          )}
        </span>
      </div>
      <p className="break-words text-[12.5px] text-fg">{row.title ?? row.job ?? 'job n/a'}</p>
      <p className="break-words text-[11.5px] text-fg-3">
        {[row.job ? `job ${row.job}` : 'job n/a', row.about ? `work of ${row.about}` : 'whose work n/a', row.project ?? 'project n/a'].join(' · ')}
      </p>
      {(row.want || row.class) && (
        <p className="mt-1 break-words text-[12px] text-fg">
          <span className="text-fg-3">Asked: </span>
          {row.want ?? 'n/a'} · class {row.class ?? 'n/a'}
        </p>
      )}
      <p className="mt-1 break-words text-[12px] text-fg-2">
        <span className="text-fg-3">Why: </span>
        {row.why_parts
          ? row.why_parts.map((part, i) =>
              part.job ? (
                <Link key={i} to={reportOf(part.job)} className="text-accent hover:underline">
                  {part.text}
                </Link>
              ) : (
                part.text
              ),
            )
          : (row.why ?? 'n/a')}
      </p>
      {row.undo && (
        <p className="break-words text-[12px] text-fg-2">
          <span className="text-fg-3">Undo: </span>
          {row.undo}
        </p>
      )}
      <div className="mt-1 flex flex-wrap items-start gap-x-3 gap-y-1 text-[11.5px]">
        {row.report ? (
          <Link to={reportOf(row.job ?? '')} className="text-accent hover:underline">
            Open report
          </Link>
        ) : (
          <span className="text-fg-3">No report to open</span>
        )}
        <details className="min-w-0 flex-1 text-fg-3">
          <summary className="cursor-pointer">Record, ledger line {row.line}</summary>
          <pre className="mt-1 font-mono text-[11px] break-all whitespace-pre-wrap text-fg-2">{JSON.stringify(row.record, null, 2)}</pre>
        </details>
      </div>
    </li>
  )
}

function Warnings({ doc }: { doc: DecisionsDocument }) {
  const lines = doc.damaged.slice(0, 10).join(', ') + (doc.damaged.length > 10 ? ' and more' : '')
  return (
    <>
      {doc.unread.length > 0 && (
        <p role="alert" className="px-5 py-1 text-[12px] text-unranked">
          Could not read all of {doc.unread.join(', ')}. Decisions or their details may be missing.
        </p>
      )}
      {doc.damaged.length > 0 && (
        <p role="alert" className="px-5 py-1 text-[12px] text-unranked">
          {doc.damaged.length === 1 ? 'Line' : 'Lines'} {lines} of ledger.jsonl cannot be read, so what {doc.damaged.length === 1 ? 'it records is' : 'they record is'} not listed.
        </p>
      )}
    </>
  )
}

export function DecisionList() {
  const [params] = useSearchParams()
  const patch = useUrlPatch()
  const { search, setSearch } = useUi()
  const filters = { who: params.get('who') ?? '', kind: params.get('kind') ?? '', project: params.get('project') ?? '', q: search.slice(0, 200) }
  const [limit, setLimit] = useState(PAGE)
  const read = useDecisions({ ...filters, limit })
  const { data: doc, isError, dataUpdatedAt, fetchStatus, isPlaceholderData } = read
  const failed = useFirstReadError(read)
  const age = useReadingOld(dataUpdatedAt, { paused: fetchStatus === 'paused' })
  const filtered = Object.values(filters).some(Boolean)
  const set = (key: string) => (value: string) => {
    setLimit(PAGE)
    patch({ [key]: value || null })
  }

  // an empty list that is partial or old is no count of nothing
  const uncounted = doc?.total === 0 && (doc.unread.length > 0 || doc.damaged.length > 0 || isError || age.old)

  if (!doc) {
    if (failed)
      return (
        <div className="p-5">
          {notThere(failed) ? (
            <p className="text-[12.5px] text-fg-3">Decisions are not available on this Console server. It does not have this route yet.</p>
          ) : (
            <Problem what="Could not read the decisions." error={failed} onRetry={() => read.refetch(KEEP_READING)} />
          )}
        </div>
      )
    return fetchStatus === 'paused' ? <OfflineLine className="p-5" /> : <LoadingState label="Loading the decisions…" className="p-5" />
  }

  return (
    <div>
      <div className="flex flex-wrap items-center gap-3 px-5 py-2.5">
        <Filter
          label="Decided by"
          value={filters.who}
          all="Everyone but you"
          options={[['everyone', 'Everyone, you too'], ['unrecorded', 'Reviewer not recorded'], ...doc.people.map((p): [string, string] => [p.slug, p.name])]}
          onChange={set('who')}
        />
        <Filter label="Kind" value={filters.kind} all="All kinds" options={doc.kinds.map((k) => [k.kind, k.label])} onChange={set('kind')} />
        <Filter label="Project" value={filters.project} all="All projects" options={doc.projects.map((p) => [p, p])} onChange={set('project')} />
        <label className="flex items-center gap-1.5 text-[12px] text-fg-3">
          Search
          <input
            type="search"
            value={filters.q}
            maxLength={200}
            onChange={(e) => {
              setLimit(PAGE)
              setSearch(e.target.value)
            }}
            className="w-52 rounded-md border border-line bg-elevated px-2 py-1 text-[12px] text-fg"
          />
        </label>
      </div>
      <div className="px-5 pb-1">
        <Freshness at={doc.generated_at} received={dataUpdatedAt} failed={isError} paused={fetchStatus === 'paused'} old={age.old} what="the decisions" nameWhenOld />
      </div>
      <Warnings doc={doc} />
      <p className="px-5 py-1 text-[11.5px] text-fg-3" aria-live="polite">
        {/* a count kept from other filters is not the count of these */}
        {isPlaceholderData ? (
          fetchStatus === 'paused' ? (
            'Number of decisions unknown'
          ) : (
            'Counting the decisions…'
          )
        ) : (
          <>
            {uncounted ? 'Number of decisions unknown' : plural(doc.total, 'decision')}
            {!uncounted && filtered && ` of ${doc.of}`}
            {doc.own_left_out > 0 && `. Your own ${doc.own_left_out} are left out.`}
          </>
        )}
      </p>
      {doc.total === 0 && doc.unread.length === 0 && doc.damaged.length === 0 && (
        <p className="px-5 py-3 text-[12.5px] text-fg-3">
          {/* an empty answer kept from other filters says nothing about these */}
          {isError || age.old || (isPlaceholderData && fetchStatus === 'paused')
            ? 'Decisions unknown.'
            : isPlaceholderData
              ? 'Loading the decisions…'
              : filtered
                ? 'No decision matches these filters.'
                : 'Nothing was decided without you yet.'}
        </p>
      )}
      {doc.rows.length > 0 && (
        <ul aria-label="Decisions" className={cn(isPlaceholderData && 'opacity-60')}>
          {doc.rows.map((row) => (
            <Row key={row.line} row={row} />
          ))}
        </ul>
      )}
      {doc.total > doc.rows.length &&
        (limit < MOST ? (
          <div className="border-t border-line px-5 py-2.5">
            <button type="button" className={BUTTON} onClick={() => setLimit((n) => Math.min(MOST, n * 4))}>
              Show older decisions
            </button>
          </div>
        ) : (
          !isPlaceholderData && <p className="border-t border-line px-5 py-2.5 text-[11.5px] text-fg-3">{doc.total - doc.rows.length} older ones are not shown. Narrow the filters to reach them.</p>
        ))}
    </div>
  )
}
