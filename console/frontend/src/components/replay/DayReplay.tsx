/**
 * Day replay: drag over one day to see who worked on what at that moment. Only recorded time is drawn; the hatched
 * rest is unknown, not idle. A day is read once, and dragging reads nothing. A page mounts <DayReplay />.
 */
import { memo, useState } from 'react'
import { Link } from 'react-router'
import { Section } from '../chrome/Section'
import { OfflineLine } from '../page/OfflineLine'
import { LoadingState } from '../ui/EmptyState'
import { NoAnswerLine } from '../ui/NoAnswer'
import { useReplay, type ReplayDay, type ReplayPerson, type ReplaySegment } from './api'

const BUTTON = 'rounded-md border border-line px-2.5 py-1 text-[12px] text-fg-2 hover:text-fg disabled:opacity-60'
const HATCH = { backgroundImage: 'repeating-linear-gradient(45deg, var(--color-fg-4) 0 1px, transparent 1px 6px)' }

const SOURCES: Record<string, string> = {
  roster: 'the team list',
  jobs: 'job records',
  kanban: 'board runs',
  delegations: 'delegated tasks',
  chats: 'chats',
  terminals: 'terminals',
}

const clock = (t: number) => new Date(t * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })

/** A time as recorded, with its date when that is another day than the one shown. */
const recorded = (t: number, day: ReplayDay) =>
  t >= day.start && t < day.end ? clock(t) : `${new Date(t * 1000).toLocaleDateString([], { month: 'short', day: 'numeric' })} ${clock(t)}`

const shift = (day: string, by: number) => {
  const d = new Date(`${day}T12:00:00Z`)
  d.setUTCDate(d.getUTCDate() + by)
  return d.toISOString().slice(0, 10)
}

/** A run shorter than a minute, or one with only its start on record, still covers that minute. */
const covers = (s: ReplaySegment, t: number) => t >= s.from - 30 && t <= Math.max(s.to, s.from + 60)

const Track = memo(function Track({ segments, start, length, until }: { segments: ReplaySegment[]; start: number; length: number; until: number }) {
  const pct = (seconds: number) => `${(seconds / length) * 100}%`
  return (
    <div aria-hidden className="absolute inset-0 overflow-hidden rounded-sm">
      <div data-testid="replay-unknown" className="absolute inset-y-0 left-0 opacity-50" style={{ ...HATCH, width: pct(Math.max(0, until - start)) }} />
      {segments.map((s) => (
        <div
          key={s.id}
          data-kind={s.kind}
          className={`absolute inset-y-0 min-w-[3px] ${s.kind === 'open' ? 'border border-accent bg-accent-soft' : s.kind === 'no_end' ? 'border-l-2 border-unranked bg-accent' : 'bg-accent'}`}
          style={{ left: pct(s.from - start), width: pct(s.to - s.from) }}
        />
      ))}
    </div>
  )
})

function What({ segment, day }: { segment: ReplaySegment; day: ReplayDay }) {
  const unended = segment.kind === 'running' ? 'still running when read' : segment.kind === 'open' ? 'still open when read' : 'no end recorded'
  const span =
    segment.end == null
      ? ` to ${unended}`
      : segment.by_close
        ? `, closed at ${recorded(segment.end, day)}; the terminal may have ended earlier`
        : ` to ${recorded(segment.end, day)}`
  return (
    <span className="break-words">
      {segment.kind === 'open' && 'Session (work inside it is not recorded): '}
      {segment.open ? (
        <Link to={segment.open} className="text-accent hover:underline">
          {segment.what}
        </Link>
      ) : (
        segment.what
      )}
      <span className="text-fg-3">
        {' '}
        · {recorded(segment.start, day)}
        {span}
      </span>
    </span>
  )
}

function Row({ person, day, at, until }: { person: ReplayPerson; day: ReplayDay; at: number; until: number }) {
  const length = day.end - day.start
  const now = person.segments.filter((s) => covers(s, at))
  const lost = now.length ? undefined : person.segments.filter((s) => s.kind === 'no_end' && s.start <= at).at(-1)
  return (
    <li aria-label={person.name} className="border-t border-line px-4 py-2">
      <div className="flex items-center gap-3">
        <span className="w-36 shrink-0 truncate text-[12.5px] font-semibold text-fg" title={person.title ?? undefined}>
          {person.name}
        </span>
        <div className="relative h-3.5 min-w-0 flex-1">
          <Track segments={person.segments} start={day.start} length={length} until={until} />
          <div aria-hidden className="absolute -inset-y-0.5 w-px bg-fg" style={{ left: `${((at - day.start) / length) * 100}%` }} />
        </div>
      </div>
      <div className="pl-[9.75rem] pt-1 text-[12px] text-fg-2">
        {now.map((s) => (
          <p key={s.id}>
            <What segment={s} day={day} />
          </p>
        ))}
        {now.length === 0 && (
          <p className="text-fg-3">
            Unknown: no record for this moment.
            {lost && (
              <>
                {' '}
                Started earlier, no end recorded: <What segment={lost} day={day} />
              </>
            )}
          </p>
        )}
      </div>
    </li>
  )
}

function Timeline({ day }: { day: ReplayDay }) {
  // nothing after the reading is drawn or reachable: that time has not happened, or was not read
  const until = Math.max(day.start, Math.min(day.end, day.generated_at))
  const last = Math.floor((until - day.start) / 60)
  const [minute, setMinute] = useState(() => (day.day === day.today ? last : Math.min(last, 12 * 60)))
  const value = Math.min(minute, last)
  const at = day.start + value * 60
  const length = Math.round((day.end - day.start) / 60)
  return (
    <>
      <div className="flex items-center gap-3 px-4 pb-1">
        <output className="w-36 shrink-0 text-[20px] font-semibold tabular-nums text-fg">{clock(at)}</output>
        {/* the slider spans the same width as the tracks, and stops where the record stops */}
        <div className="min-w-0 flex-1">
          <input
            type="range"
            aria-label="Time of day"
            aria-valuetext={clock(at)}
            min={0}
            max={last}
            value={value}
            onChange={(e) => setMinute(Number(e.target.value))}
            className="block accent-accent"
            style={{ width: `${(last / length) * 100}%` }}
          />
        </div>
      </div>
      <p className="px-4 pb-2 text-[11px] text-fg-3">
        Solid: a run on record (it may include waiting for an answer). Outlined: a session, up to its end or close on record, or
        the time read; its terminal may have ended before it was closed. Hatched: unknown, not idle.
      </p>
      <p className="px-4 pb-2 text-[11px] text-fg-3">
        A finished Console chat is kept for about two hours, less when there are many, so older chats are missing here.
      </p>
      {day.people.length === 0 ? (
        <p className="border-t border-line px-4 py-3 text-[12.5px] text-fg-3">No run or job record for this day. What anybody did is unknown.</p>
      ) : (
        <ul>
          {day.people.map((person) => (
            <Row key={person.id} person={person} day={day} at={at} until={until} />
          ))}
        </ul>
      )}
      {day.no_record.length > 0 && (
        <p className="border-t border-line px-4 py-2.5 text-[12px] text-fg-3">
          Nothing on record this day, so unknown: {day.no_record.join(', ')}.
        </p>
      )}
    </>
  )
}

function Replay() {
  const [wanted, setWanted] = useState('')
  const replay = useReplay(wanted)
  const day = replay.data
  const waiting = replay.isPlaceholderData
  const shown = wanted || day?.day || ''
  const today = day?.today ?? ''
  const go = (next: string) => setWanted(next >= today ? '' : next)

  return (
    <>
      {today && (
        <div className="flex flex-wrap items-center gap-2 px-4 pb-2">
          <button type="button" className={BUTTON} onClick={() => go(shift(shown, -1))}>
            Previous day
          </button>
          <input
            type="date"
            aria-label="Day"
            value={shown}
            max={today}
            onChange={(e) => e.target.value && go(e.target.value)}
            className="rounded-md border border-line bg-transparent px-1.5 py-0.5 text-[12px] text-fg"
          />
          <button type="button" className={BUTTON} disabled={shown >= today} onClick={() => go(shift(shown, 1))}>
            Next day
          </button>
          {day && !waiting && (
            <span className="ml-auto flex items-center gap-2 text-[11px] text-fg-3">
              Read at {clock(day.generated_at)}
              <button type="button" className={BUTTON} disabled={replay.isFetching} onClick={() => void replay.refetch()}>
                Reload
              </button>
            </span>
          )}
        </div>
      )}
      {replay.isError && (
        <div role="alert" className="flex flex-col items-start gap-2 px-4 pb-3 text-[12.5px] text-fg-2">
          <p>Could not read that day.</p>
          <NoAnswerLine error={replay.error} />
          <button type="button" className={BUTTON} onClick={() => void replay.refetch()}>
            Try reading the day again
          </button>
          {wanted && (
            <button type="button" className={BUTTON} onClick={() => setWanted('')}>
              Back to today
            </button>
          )}
          <details className="text-[11px] text-fg-3">
            <summary className="cursor-pointer">Details</summary>
            <code className="break-all">{replay.error.message}</code>
          </details>
        </div>
      )}
      {(!day || waiting) && !replay.isError && (replay.fetchStatus === 'paused' ? <OfflineLine className="px-4 pb-3" /> : <LoadingState label="Reading the day…" className="px-4 pb-3" />)}
      {day && !waiting && (
        <>
          {day.unread.length > 0 && (
            <p role="alert" className="px-4 pb-2 text-[12px] text-unranked">
              Could not read all of {day.unread.map((s) => SOURCES[s] ?? s).join(', ')}. Work may be missing.
            </p>
          )}
          <Timeline key={day.day} day={day} />
        </>
      )}
    </>
  )
}

/** Closed until asked for, so that opening History reads nothing more. */
export function DayReplay() {
  const [open, setOpen] = useState(false)
  return (
    <Section
      title="Day replay"
      right={
        <button type="button" aria-expanded={open} className={BUTTON} onClick={() => setOpen(!open)}>
          {open ? 'Hide' : 'Look back at a day'}
        </button>
      }
    >
      {open && <Replay />}
    </Section>
  )
}
