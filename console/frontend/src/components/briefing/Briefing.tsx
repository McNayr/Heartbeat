/**
 * "While you were away": what needs the CEO, what went live, what was sent back (and what then made it) and what was
 * decided without him since his last visit. Self-contained, for a page to mount: `<Briefing />`. Each line opens its record.
 * `onToday` leaves what needs him to that page, shows only the parts with something in them, names an unread source
 * once, and with nothing new is one quiet line. It prints only plain words there; a line's record stays as written.
 * There, what is live comes first, merges are one line after it, and lines in a row that read the same are one line.
 * The time of the last visit is moved on only after the four dated sections were read in full, so after a source that
 * could not be read, a returning browser asks from the same time again. A first visit has no saved time: it is not
 * saved either, and the next look asks for the backend's first-visit window as it is then, so older items drop off.
 * Damaged lines and older lines cut from a log are named but do not hold the time back (see WONT_COME_BACK).
 */
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router'
import { zonedTime } from '../../lib/time'
import { Freshness, useReadingOld } from '../page/Freshness'
import { plainTitle } from '../today/plain'
import { NoAnswerLine } from '../ui/NoAnswer'
import { fetchBriefing, type BriefingDoc, type BriefingItem, type Section } from './api'
import { markSeen, sinceFor } from './visit'

/** Lines a section shows before "and N more". */
const LIMIT = 3
const REFRESH_MS = 60_000
const OLD_AFTER_MS = 3 * 60_000
/**
 * How the backend's unread names start when reading again would not help: "part of the ledger", "part of the approvals
 * log", "older command approvals", "older lines of the tick log of ...". briefing.py writes them: reword both together.
 */
const WONT_COME_BACK = ['part of ', 'older ']

const SECTIONS = [
  { key: 'needs_you', title: 'Needs you', nothing: 'Nothing needs you.' },
  { key: 'live', title: 'Went live', nothing: 'Nothing went live.' },
  { key: 'sent_back', title: 'Sent back', nothing: 'Nothing was sent back.' },
  { key: 'decided', title: 'Decided without you', nothing: 'Nothing was decided without you.' },
  // on Today a part of its own under the others, and in no count
  { key: 'made_it', title: 'Sent back, then made it', nothing: 'Nothing to show.' },
] as const

const clock = (at: number) => zonedTime(at * 1000) ?? 'unknown'
/** A time of day, without its day; `zone` false where the line names the zone later. */
const timeOfDay = (at: number, zone = true) =>
  new Date(at * 1000).toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit', ...(zone && { timeZoneName: 'short' }) })
const zoneAt = (at: number) => timeOfDay(at).split(/\s/).pop()
const DAY_S = 24 * 3600
const OLDEST_DAYS = 14 // the backend's OLDEST_S

/**
 * "Since ...": with the day's name, or the date instead after six days, or when it is an earlier day with the same name as
 * the report's, and saying so when the report was cut off at its oldest.
 */
function sinceWords({ since, generated_at }: BriefingDoc, zone = true): string {
  const age = generated_at - since
  const from = new Date(since * 1000)
  const to = new Date(generated_at * 1000)
  const dated = age > 6 * DAY_S || (from.getDay() === to.getDay() && from.toDateString() !== to.toDateString())
  const day = from.toLocaleDateString('en-US', dated ? { month: 'short', day: 'numeric' } : { weekday: 'short' })
  const limit = age >= OLDEST_DAYS * DAY_S - 1 ? ` (it looks back ${OLDEST_DAYS} days at most)` : ''
  return `Since ${day}${dated ? ',' : ''} ${timeOfDay(since, zone)}${limit}`
}

/** Today says what needs him itself; these are the rest. */
const PAST = SECTIONS.filter((s): s is Exclude<(typeof SECTIONS)[number], { key: 'needs_you' }> => s.key !== 'needs_you')

const unreadIn = (doc: BriefingDoc, sections: readonly (typeof SECTIONS)[number][]) => [...new Set(sections.flatMap((s) => doc[s.key].unread))]

/** A report line as Today may print it: technical text becomes a plain line, technical pieces of the detail go. */
function plainItem(section: (typeof PAST)[number]['key'], item: BriefingItem): BriefingItem {
  const instead =
    section === 'made_it' ? 'A job that was sent back made it' : section === 'sent_back' ? 'A job was sent back' : section === 'decided' ? 'A decision on a job' : item.id.startsWith('merge:') ? 'A change was merged' : 'A change went live'
  const detail = item.detail.split(' · ').flatMap((piece) => plainTitle(piece, 200) ?? [])
  return { ...item, text: plainTitle(item.text, 200) ?? instead, detail: detail.join(' · ') }
}

/** Unread sources as Today may name them; a name with a technical folder in it is just a tick log. */
const plainNames = (unread: string[]) => [...new Set(unread.map((name) => plainTitle(name) ?? 'a tick log'))]

const isMerge = (item: BriefingItem) => item.id.startsWith('merge:') // merged, with no LIVE line yet
// the backend says this on every merge line or on none: none when it cannot tell
const notLive = (items: BriefingItem[]) => items.some((i) => i.detail.includes('not yet reported live'))
const readsAs = (item: BriefingItem) => `${item.text}\n${item.detail}`

/** A section's lines, each with the items it stands for: live first, and neighbours that read the same together. */
function together(items: BriefingItem[]): BriefingItem[][] {
  const live = (i: BriefingItem) => i.id.startsWith('live:')
  const rows: BriefingItem[][] = []
  for (const item of [...items.filter(live), ...items.filter((i) => !live(i))]) {
    const last = rows[rows.length - 1]
    if (last && readsAs(last[0]!) === readsAs(item)) last.push(item)
    else rows.push([item])
  }
  return rows
}

function mergedWords(merges: BriefingItem[], others: boolean): string {
  const are = merges.length === 1 ? 'change is' : 'changes are'
  return `${merges.length} ${others ? 'more ' : ''}${are} merged${notLive(merges) ? ', not live yet' : ''}`
}

/** What was found, counted; '' with nothing. */
function counts({ live, sent_back, decided }: BriefingDoc, needs: number): string {
  const parts: string[] = []
  if (needs) parts.push(`${needs} ${needs === 1 ? 'thing needs' : 'things need'} you`)
  const merged = live.items.filter(isMerge).length
  const went = live.items.length - merged
  if (went) parts.push(`${went} went live`)
  if (merged) parts.push(`${merged} merged${notLive(live.items) ? ', not yet live' : ''}`)
  if (sent_back.items.length) parts.push(`${sent_back.items.length} sent back`)
  if (decided.items.length) parts.push(`${decided.items.length} decided without you`)
  return parts.length ? `${parts.join(', ')}.` : ''
}

/** The report's first sentence. A source that was not read comes first, and then nothing is called quiet. */
export function headline(doc: BriefingDoc): string {
  const unread = unreadIn(doc, SECTIONS)
  const found = counts(doc, doc.needs_you.items.length)
  if (unread.length) return [`Could not read ${unread.join(', ')}.`, found].filter(Boolean).join(' ')
  return found || (doc.made_it.items.length ? 'Nothing needs you.' : 'Nothing new, and nothing needs you.')
}

const LINE = 'line-clamp-2 block w-full text-left break-words text-[12.5px] text-fg hover:underline'

const RECORD = 'mt-1 border-l border-line pl-2 text-[11.5px] break-words text-fg-2'

const recordRows = (record: string[]) => (record.length ? record.map((row, i) => <p key={i}>{row}</p>) : <p>n/a</p>)

/** One line for several items. Opened, each has its record; its words only where they differ from those just above. */
function Group({ items, words, said }: { items: BriefingItem[]; words: ReactNode; said?: string }) {
  const [shown, setShown] = useState(false)
  return (
    <li className="min-w-0">
      <button type="button" aria-expanded={shown} onClick={() => setShown(!shown)} className={LINE}>
        {words}
      </button>
      {shown && (
        <div className={`${RECORD} flex flex-col gap-2`}>
          {items.map((item, i) => (
            <div key={item.id}>
              {item.text !== (i ? items[i - 1]!.text : said) && <p className="text-fg">{item.text}</p>}
              {recordRows(item.record)}
              {item.open && (
                <Link to={item.open} className="underline hover:text-fg">
                  Open
                </Link>
              )}
            </div>
          ))}
        </div>
      )}
    </li>
  )
}

function Line({ item }: { item: BriefingItem }) {
  const [shown, setShown] = useState(false)
  const words = (
    <>
      {item.text}
      {item.detail && <span className="text-fg-3"> · {item.detail}</span>}
    </>
  )
  return (
    <li className="min-w-0">
      {item.open ? (
        <Link to={item.open} className={LINE}>
          {words}
        </Link>
      ) : (
        <button type="button" aria-expanded={shown} onClick={() => setShown(!shown)} className={LINE}>
          {words}
        </button>
      )}
      {shown && <div className={RECORD}>{recordRows(item.record)}</div>}
    </li>
  )
}

/**
 * `nothing` null: the report around it names what was not read, so this part does not.
 * `compact` (Today): lines are made by `together`, and the merges are one line of their own, never cut off with the rest.
 * `newest`: only the newest line until asked, and the button for the others gives no number.
 */
function Part({ title, nothing, section, compact = false, newest = false }: { title: string; nothing: string | null; section: Section; compact?: boolean; newest?: boolean }) {
  const [all, setAll] = useState(false)
  const { items, unread } = section
  const merges = compact ? items.filter(isMerge) : []
  const rows = compact ? together(items.filter((i) => !isMerge(i))) : items.map((i) => [i])
  const limit = newest ? 1 : LIMIT
  const more = rows.slice(limit).reduce((n, row) => n + row.length, 0)
  return (
    <section aria-label={title} className="flex min-w-0 flex-col gap-1">
      <h3 className="text-[12px] font-semibold text-fg-2">{title}</h3>
      {nothing != null && unread.length > 0 && <p className="text-[12px] text-attention">Could not read {unread.join(', ')}.</p>}
      {items.length === 0 && unread.length === 0 && <p className="text-[12px] text-fg-3">{nothing}</p>}
      {rows.length > 0 && (
        <ul className="flex flex-col gap-1">
          {(all ? rows : rows.slice(0, limit)).map((row) => {
            const first = row[0]!
            if (row.length === 1) return <Line key={first.id} item={first} />
            const words = (
              <>
                {first.text}
                <span className="text-fg-3">
                  {first.detail && ` · ${first.detail}`} · {row.length} like this
                </span>
              </>
            )
            // keyed by its oldest item: a newer one like it joins at the front, and an opened line stays open
            return <Group key={row[row.length - 1]!.id} items={row} words={words} said={first.text} />
          })}
        </ul>
      )}
      {more > 0 && (
        <button type="button" onClick={() => setAll(!all)} className="self-start text-[12px] text-fg-3 hover:text-fg hover:underline">
          {all ? 'Show fewer' : newest ? 'Show the others' : `and ${more} more`}
        </button>
      )}
      {merges.length > 0 && (
        <ul>
          <Group items={merges} words={mergedWords(merges, rows.length > 0)} />
        </ul>
      )}
    </section>
  )
}

/**
 * Asking again clears the error, so the box keeps the last words it had; with none, it offers no details.
 * The button says it is trying only after a click, so the timed requests do not change it.
 */
function Failed({ error, retry }: { error: unknown; retry: () => Promise<unknown> }) {
  const [trying, setTrying] = useState(false)
  const again = () => {
    setTrying(true)
    void retry().finally(() => setTrying(false))
  }
  const said = error instanceof Error ? error.message : String(error ?? '')
  const [kept, setKept] = useState(said)
  if (said && said !== kept) setKept(said)
  const message = said || kept
  const [last, setLast] = useState(error)
  if (error && error !== last) setLast(error)
  return (
    <div role="alert" className="flex flex-col items-start gap-1 text-[12.5px]">
      <p className="text-attention">Could not read the morning report.</p>
      <NoAnswerLine error={error ?? last} />
      <button type="button" onClick={again} className="text-fg-2 underline hover:text-fg">
        {trying ? 'Trying again…' : 'Try again'}
      </button>
      {message && (
        <details className="text-[11.5px] text-fg-3">
          <summary>Details</summary>
          <p className="break-words">{message}</p>
          <button type="button" onClick={() => void navigator.clipboard?.writeText(message)} className="underline hover:text-fg">
            Copy
          </button>
        </details>
      )}
    </div>
  )
}

const visible = () => document.visibilityState !== 'hidden'

export function Briefing({ onToday = false }: { onToday?: boolean }) {
  // an "arrival" is the mount, and each return to the tab
  const [visit, setVisit] = useState(() => ({ since: sinceFor(), arrived: Date.now() }))
  const marked = useRef(0)
  const { data, error, dataUpdatedAt, errorUpdatedAt, fetchStatus, isFetched, refetch } = useQuery({
    queryKey: ['briefing', visit.since],
    queryFn: () => fetchBriefing(visit.since),
    refetchInterval: REFRESH_MS,
  })

  useEffect(() => {
    const back = () => {
      if (!visible()) return
      setVisit({ since: sinceFor(), arrived: Date.now() })
      void refetch()
    }
    document.addEventListener('visibilitychange', back)
    return () => document.removeEventListener('visibilitychange', back)
  }, [refetch])

  useEffect(() => {
    if (!data || marked.current === visit.arrived || dataUpdatedAt < visit.arrived || !visible()) return
    const unread = [data.live, data.sent_back, data.made_it, data.decided].flatMap((s) => s.unread)
    if (unread.some((u) => !WONT_COME_BACK.some((start) => u.startsWith(start)))) return
    marked.current = visit.arrived
    markSeen(data.since, data.generated_at)
  }, [data, dataUpdatedAt, visit.arrived])

  const stale = !!data && !!error && errorUpdatedAt > dataUpdatedAt
  // without the warning's wait: an old reading cannot say that nothing is new
  const { aged } = useReadingOld(dataUpdatedAt, { limit: OLD_AFTER_MS, paused: fetchStatus === 'paused' })
  const unread = data && onToday ? plainNames(unreadIn(data, PAST)) : []
  const found = data && onToday ? counts(data, 0) : ''
  // quiet while the reading is fresh: the header gives its time
  const warning = data && (
    <Freshness at={new Date(data.generated_at * 1000).toISOString()} failed={stale} received={dataUpdatedAt} limit={OLD_AFTER_MS} paused={fetchStatus === 'paused'} arriving quiet />
  )

  if (data && onToday && !found && !unread.length && !data.made_it.items.length) {
    return (
      <section aria-label="While you were away" className="min-w-0">
        {warning}
        <p className="text-[12.5px] text-fg-3">
          {stale || aged
            ? `What is new ${sinceWords(data).replace('Since', 'since')} is unknown: the morning report is not up to date.`
            : `Nothing new ${sinceWords(data).replace('Since', 'since')}.`}
        </p>
      </section>
    )
  }
  return (
    <section aria-label="While you were away" className="glass flex min-w-0 flex-col gap-2 rounded-panel p-3">
      <header className="flex flex-wrap items-baseline justify-between gap-x-3">
        <h2 className="text-[15px] font-semibold text-fg">While you were away</h2>
        {data && (
          <p className="text-[11.5px] text-fg-3">
            {sinceWords(data, zoneAt(data.since) !== zoneAt(data.generated_at))} · Updated {clock(data.generated_at)}
          </p>
        )}
      </header>
      {!data && !isFetched && <p role="status" className="text-[12.5px] text-fg-3">Reading what happened…</p>}
      {!data && isFetched && <Failed error={error} retry={() => refetch()} />}
      {data && (
        <>
          {warning}
          {unread.length > 0 && <p className="text-[12px] text-attention">Could not read {unread.join(', ')}.</p>}
          {(!onToday || found) && (
            <p data-testid="briefing-headline" className="text-[12.5px] text-fg-2">{onToday ? found : headline(data)}</p>
          )}
          {(!onToday || found) && (
            <div className={onToday ? 'grid gap-3 md:grid-cols-3' : 'grid gap-3 md:grid-cols-2'}>
              {onToday
                ? PAST.filter((s) => s.key !== 'made_it' && data[s.key].items.length > 0).map((s) => (
                    <Part key={s.key} title={s.title} nothing={null} compact section={{ ...data[s.key], items: data[s.key].items.map((i) => plainItem(s.key, i)) }} />
                  ))
                : SECTIONS.map((s) => <Part key={s.key} title={s.title} nothing={s.nothing} section={data[s.key]} />)}
            </div>
          )}
          {onToday && data.made_it.items.length > 0 && (
            <Part title="Sent back, then made it" nothing={null} newest section={{ ...data.made_it, items: data.made_it.items.map((i) => plainItem('made_it', i)) }} />
          )}
        </>
      )}
    </section>
  )
}
