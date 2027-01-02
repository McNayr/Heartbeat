/**
 * What got finished today and what is next, from /api/today. Titles are plain words; whatever is not (ids, commits,
 * branches, briefs) sits under Details.
 */
import type { ReactNode } from 'react'
import { KEEP_READING, useToday } from '../../api/queries'
import type { FinishedItem, ListName, NextItem, NextSource, Today, Verdict } from '../../api/today'
import { cn } from '../../lib/cn'
import { useFirstReadError } from '../../lib/keptError'
import { Freshness, useReadingOld } from '../page/Freshness'
import { OfflineLine } from '../page/OfflineLine'
import { Problem } from '../page/Problem'
import { Empty, OpenLink } from '../today/parts'
import { plainText, plainTitle, route } from '../today/plain'
import { isoOf } from '../today/time'
import { LoadingState } from '../ui/EmptyState'

const VERDICT: Record<Verdict, { label: string; className: string }> = {
  accept: { label: 'accepted', className: 'border-active/50 text-active' },
  rework: { label: 'sent back', className: 'border-unranked/50 text-unranked' },
  override: { label: 'override', className: 'border-attention/50 text-attention' },
  none: { label: 'not reviewed', className: 'border-line-strong text-fg-3' },
}

const BADGE = 'rounded-full border px-2 text-[11px] leading-[18px] whitespace-nowrap'
const ROW = 'block rounded-md px-1 py-0.5'

/** A staff job's report opens over the page he is on (`here`); any other link stays as the backend sent it. */
export function reportOn(here: string, open: string): string {
  const [path, query] = route(open).split('?')
  const params = new URLSearchParams(query)
  const job = params.get('job')
  if (path !== '/office' || !job || params.get('report') !== '1') return route(open)
  return `${here}&${new URLSearchParams({ job, report: '1' })}`
}

/** A person's name when it is one, else nothing. */
const person = (who: string) => (who ? plainText(who, 40) : null)

export function Details({ lines }: { lines: (string | false | null)[] }) {
  return (
    <details className="px-1 text-[11.5px] text-fg-3">
      <summary className="cursor-pointer text-fg-4">Details</summary>
      {lines
        .filter((line): line is string => !!line)
        .map((line, i) => (
          <p key={i} className="font-mono break-words whitespace-pre-wrap">
            {line}
          </p>
        ))}
    </details>
  )
}

/** today.py's names for its sources, in plain words. */
const UNREAD_NAMES = new Map([
  ['dispatch', 'job records'],
  ['runs', 'run records'],
  ['herdr', 'the agent windows'],
  ['ledger', 'the decision record'],
  ['git log', 'the change history'],
  ['workspace git log', 'the change history'],
  ['plan folder', 'the plan'],
  ['directive', 'your directive'],
  ['cron store', 'the schedule'],
  ['finished today', 'the list itself'],
])

const sourceWords = (names: string[]) => [...new Set(names.map((name) => UNREAD_NAMES.get(name) ?? 'another source'))].join(', ')

/**
 * An empty list. The backend also sends [] for a source it could not read, so this says there is nothing only when
 * `unread` is [] (every source was read). null: it is not known.
 */
export function NothingToShow({ what, nothing, unread }: { what: string; nothing: string; unread: string[] | null }) {
  if (unread?.length === 0) return <Empty>{nothing}</Empty>
  return <Empty>{`No ${what} to show. ${unread ? `Could not read: ${sourceWords(unread)}.` : "I can't tell yet whether every source was read."}`}</Empty>
}

/** The backend's "not checked" names no source: it could not work out which were read. */
function unreadOf(data: Today, name: ListName, stale: boolean): string[] | null {
  const unread = data.lists_unread?.[name] ?? null
  if (!unread || unread.includes('not checked')) return null
  // after a failed refresh, or once the reading is old, "all were read" is about an earlier time
  return stale && unread.length === 0 ? null : unread
}

function Listing({ title, name, children }: { title: string; name: ListName; children: (data: Today, unread: string[] | null) => ReactNode }) {
  const today = useToday()
  const data = today.data
  const { old, aged } = useReadingOld(today.dataUpdatedAt, { paused: today.fetchStatus === 'paused', arriving: true })
  const unread = data ? unreadOf(data, name, today.isError || aged) : null
  const failed = useFirstReadError(today)
  return (
    <section aria-label={title} className="size-full overflow-y-auto px-5 py-4">
      <div className="mx-auto max-w-[820px] space-y-2">
        <h2 className="text-[14px] font-semibold text-fg">{title}</h2>
        {data && <Freshness at={isoOf(data.generated_at)} failed={today.isError} old={old} />}
        {failed && <Problem what={`Could not read ${title.toLowerCase()}.`} error={failed} onRetry={() => today.refetch(KEEP_READING)} />}
        {!data && !failed && (today.fetchStatus === 'paused' ? <OfflineLine /> : <LoadingState label="Reading…" />)}
        {data && data[name].length > 0 && !!unread?.length && (
          <p className="text-[12px] text-attention">Could not read: {sourceWords(unread)}. This list may be incomplete.</p>
        )}
        {data && children(data, unread)}
      </div>
    </section>
  )
}

function FinishedRow({ item }: { item: FinishedItem }) {
  const who = person(item.who)
  const failed = item.what.endsWith('(stopped with an error)')
  const fallback = who ? `Job for ${who}${failed ? ' (stopped with an error)' : ''}` : item.merged ? 'A change was merged' : 'A finished job'
  return (
    <li className="rounded-card border border-line bg-panel/70 px-2 py-1.5">
      <OpenLink to={reportOn('/work?pane=finished', item.open)} data-testid="done-card" className={ROW}>
        <p className="text-[13px] text-fg">{plainTitle(item.what) ?? fallback}</p>
        <p className="mt-1 flex flex-wrap items-center gap-1.5 text-[11.5px] text-fg-3">
          {who && <span>{who}</span>}
          <span className={cn(BADGE, VERDICT[item.verdict].className)}>{VERDICT[item.verdict].label}</span>
          {person(item.reviewed_by) && <span>by {item.reviewed_by}</span>}
          {item.merged && <span className={cn(BADGE, 'border-accent/50 text-accent-strong')}>merged</span>}
        </p>
      </OpenLink>
      <Details lines={[item.what, item.id, item.merged && `Commit ${item.merged}`]} />
    </li>
  )
}

export function FinishedList() {
  return (
    <Listing title="Finished today" name="finished_today">
      {({ finished_today: items }, unread) =>
        items.length === 0 ? (
          <NothingToShow what="finished work" nothing="Nothing finished today." unread={unread} />
        ) : (
          <ul className="grid gap-1.5">
            {items.map((item, i) => (
              <FinishedRow key={item.id || i} item={item} />
            ))}
          </ul>
        )
      }
    </Listing>
  )
}

/** next_up carries no `open`, so a row goes to the screen its source lives on. */
const SOURCE_ROUTE: Record<NextSource, string> = { directive: '/chat', plan: '/projects', tick: '/team?pane=history' }
const SOURCE_WORDS: Record<NextSource, string> = { directive: 'directive', plan: 'plan', tick: 'check-in' }

function NextRow({ item }: { item: NextItem }) {
  const owner = person(item.owner)
  return (
    <li className="rounded-card border border-line bg-panel/70 px-2 py-1.5">
      <OpenLink to={item.source ? SOURCE_ROUTE[item.source] : '/work?pane=board'} data-testid="next-card" className={ROW}>
        <p className="text-[13px] text-fg">{plainTitle(item.what) ?? (owner ? `Job for ${owner}` : 'A job with no short title')}</p>
        <p className="mt-1 flex items-center gap-1.5 text-[11.5px] text-fg-3">
          <span>{owner ?? 'no owner'}</span>
          {item.source && <span className={cn(BADGE, 'border-line-strong')}>{SOURCE_WORDS[item.source]}</span>}
        </p>
      </OpenLink>
      <Details lines={[item.what, item.id]} />
    </li>
  )
}

export function NextList() {
  return (
    <Listing title="Next up" name="next_up">
      {({ next_up: items }, unread) =>
        items.length === 0 ? (
          <NothingToShow what="upcoming work" nothing="Nothing is lined up next." unread={unread} />
        ) : (
          <ul className="grid gap-1.5">
            {items.map((item, i) => (
              <NextRow key={item.id || i} item={item} />
            ))}
          </ul>
        )
      }
    </Listing>
  )
}
