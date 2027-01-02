/**
 * The alert trial: what reached him in the last days, and which lane each alert would have had. It only reads; nothing is
 * held back or sent. A page mounts <WakeBudget />; each lane's count opens on its list.
 */
import { Link } from 'react-router'
import { useFirstReadError } from '../../lib/keptError'
import { zonedTime } from '../../lib/time'
import { Section } from '../chrome/Section'
import { Freshness, useReadingOld } from '../page/Freshness'
import { OfflineLine } from '../page/OfflineLine'
import { LoadingState } from '../ui/EmptyState'
import { NoAnswerLine } from '../ui/NoAnswer'
import { useWakeBudget, type Lane, type WakeBudget as Doc, type WakeItem } from './api'

const OLD_AFTER_MS = 3 * 60_000

const LANES: { key: Lane; label: string; what: (cap: number) => string }[] = [
  { key: 'now', label: 'Now', what: () => 'At once, with no limit' },
  { key: 'today', label: 'Today', what: (cap) => `At most ${cap} a day; the rest wait` },
  { key: 'digest', label: 'Digest', what: () => 'In one summary a day' },
  { key: 'silent', label: 'Silent', what: () => 'No alert' },
]
const SOURCE: Record<WakeItem['source'], string> = { question: 'Question', approval: 'Approval', message: 'Message' }

/** "Wed, Dec 30" for the backend's YYYY-MM-DD. Noon, so that no time zone moves it to another day. */
const dayName = (day: string) => new Date(`${day}T12:00:00`).toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' })

const things = (n: number) => `${n} ${n === 1 ? 'thing' : 'things'}`

function headline(doc: Doc, notCurrent: boolean): string {
  const total = doc.items.length
  const span = doc.days.length === 1 ? 'today' : `in the last ${doc.days.length} days`
  if (total) return `${doc.unread.length ? 'At least ' : ''}${things(total)} reached you ${span}.`
  return doc.unread.length || notCurrent ? 'What reached you is not known.' : `Nothing reached you ${span}.`
}

/** What the daily limit would have cost; '' when it cost nothing. */
function price({ held, waiting, late }: Doc): string {
  const parts: string[] = []
  if (held) parts.push(`${things(held)} would have come on a later day`)
  if (waiting) parts.push(`${things(waiting)} would still be waiting`)
  if (late) parts.push(`${things(late)} would have missed a deadline`)
  return parts.length ? `With the daily limit, ${parts.join(', ')}.` : ''
}

function Row({ item }: { item: WakeItem }) {
  const facts = [
    SOURCE[item.source],
    item.from ?? 'sender n/a',
    (item.at != null && zonedTime(item.at * 1000, { date: true })) || 'time n/a',
    item.due && `due ${dayName(item.due)}`,
    item.lane === 'today' && (item.shown_on ? `shown ${dayName(item.shown_on)}` : 'still waiting'),
  ].filter(Boolean)
  return (
    <li className="border-t border-line py-2">
      <p className="text-[12.5px] break-words text-fg">
        {item.open ? (
          <Link to={item.open} className="hover:underline">
            {item.title}
          </Link>
        ) : (
          item.title
        )}
      </p>
      {item.detail && <p className="text-[12px] break-words text-fg-2">{item.detail}</p>}
      <p className="text-[11.5px] text-fg-3">{facts.join(' · ')}</p>
      <p className="text-[11.5px] text-fg-3">{item.why}</p>
      {item.late && <p className="text-[11.5px] text-attention">It would have missed its deadline.</p>}
    </li>
  )
}

function LaneList({ doc, lane }: { doc: Doc; lane: (typeof LANES)[number] }) {
  const items = doc.items.filter((i) => i.lane === lane.key)
  const words = (
    <>
      <span className="font-semibold text-fg">{`${lane.label}: ${items.length}`}</span>
      <span className="text-fg-3">{` · ${lane.what(doc.cap)}`}</span>
    </>
  )
  if (!items.length) return <p className="border-t border-line py-2 text-[12.5px]">{words}</p>
  return (
    <details className="border-t border-line py-2 text-[12.5px]">
      <summary className="cursor-pointer">{words}</summary>
      <ul aria-label={`${lane.label} lane`} className="mt-2 pl-4">
        {items.map((item) => (
          <Row key={item.id} item={item} />
        ))}
      </ul>
    </details>
  )
}

function Days({ doc }: { doc: Doc }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-[12px] text-fg-2">
        <caption className="sr-only">Each day: what came, and what the lanes would have done with it</caption>
        <thead className="text-fg-3">
          <tr>
            {['Day', 'Came', 'Now', 'Today', 'Left waiting', 'Digest', 'Silent'].map((name) => (
              <th key={name} scope="col" className="py-1 pr-3 font-medium">
                {name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {[...doc.days].reverse().map((d) => (
            <tr key={d.day} className="border-t border-line">
              <th scope="row" className="py-1 pr-3 font-normal text-fg">
                {dayName(d.day)}
              </th>
              {[d.arrived, d.now, d.today, d.waiting, d.digest, d.silent].map((n, i) => (
                <td key={i} className="py-1 pr-3 tabular-nums">
                  {n}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function WakeBudget() {
  const query = useWakeBudget()
  const doc = query.data
  const failed = useFirstReadError(query)
  const paused = query.fetchStatus === 'paused'
  const age = useReadingOld(query.dataUpdatedAt, { limit: OLD_AFTER_MS, paused })
  const retry = () => query.refetch()
  const cost = doc ? price(doc) : ''
  return (
    <Section title="Alert trial">
      <div className="flex flex-col gap-2 px-4 pb-3 text-[12.5px] text-fg-2">
        <p>A trial of fewer, better-timed alerts. It only counts: nothing is changed, held back or sent.</p>
        {!doc && !failed && (paused ? <OfflineLine /> : <LoadingState label="Counting alerts…" />)}
        {failed && (
          <div role="alert" className="flex flex-col items-start gap-2">
            <p>Could not read the alert trial.</p>
            <NoAnswerLine error={failed} />
            <button type="button" onClick={retry} className="rounded-md border border-line px-2.5 py-1 text-[12px] text-fg-2 hover:text-fg">
              Try again
            </button>
            <details className="text-[11.5px] text-fg-3">
              <summary className="cursor-pointer">Details</summary>
              <p className="break-words">{failed instanceof Error ? failed.message : failed}</p>
            </details>
          </div>
        )}
        {doc && (
          <>
            <Freshness
              at={new Date(doc.generated_at * 1000).toISOString()}
              failed={query.isError}
              old={age.old}
              onRetry={query.isError || age.old ? retry : undefined}
            />
            {doc.unread.length > 0 && (
              <p role="alert" className="text-[12px] text-attention">
                Could not read {doc.unread.join(', ')}. The counts may be too low.
              </p>
            )}
            <p className="text-[13.5px] font-semibold text-fg">{headline(doc, query.isError || age.aged)}</p>
            {doc.items.length > 0 && (
              <>
                {cost && <p>{cost}</p>}
                <div>
                  {LANES.map((lane) => (
                    <LaneList key={lane.key} doc={doc} lane={lane} />
                  ))}
                </div>
                <Days doc={doc} />
                {doc.undated > 0 && <p className="text-[11.5px] text-fg-3">{things(doc.undated)} without a usable time: counted under Now, and on no day.</p>}
              </>
            )}
            <p className="text-[11.5px] text-fg-3">What cannot be placed counts as Now. A prompt you answered by typing in its own terminal leaves no record, so it is not counted. Nor is a prompt in Master Control’s chat that ran out before you answered, or a staff prompt that ran out before anybody checked or answered it.</p>
          </>
        )}
      </div>
    </Section>
  )
}
