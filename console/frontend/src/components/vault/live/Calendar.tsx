/** TaskNotes' calendar and agenda: a month grid, a week or a list of days, from the events the server found. */
import { useState } from 'react'
import { PathLink, type Open } from './Parts'
import type { LiveEvent, LiveResult } from './api'

const day = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
const add = (d: Date, n: number) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n)
const label = (d: Date) => d.toLocaleDateString('en', { weekday: 'short', month: 'short', day: 'numeric' })
const BUTTON = 'cursor-pointer rounded border border-line px-2 py-0.5 text-[11.5px] text-fg-2 hover:bg-tint/[0.04]'

function Events({ events, onOpen }: { events: (LiveEvent & { overdue?: boolean })[]; onOpen: Open }) {
  return (
    <ul className="space-y-0.5">
      {events.map((e, i) => (
        <li key={i} className={e.done ? 'text-fg-3 line-through' : 'text-fg-2'}>
          {e.time && <span className="mr-1 font-mono text-fg-3">{e.time}</span>}
          <PathLink path={e.path} label={e.title} onOpen={onOpen} />
          <span className={`ml-1 text-[10.5px] ${e.overdue ? 'text-attention' : 'text-fg-3'}`}>{e.overdue ? `overdue (${e.kind} ${e.date})` : e.kind}</span>
        </li>
      ))}
    </ul>
  )
}

export function Calendar({ data, onOpen, today = new Date() }: { data: LiveResult; onOpen: Open; today?: Date }) {
  const { mode, firstDay, days, overdueOnToday } = data.calendar ?? { mode: 'dayGridMonth', firstDay: 1, days: 7, overdueOnToday: false }
  const [page, setPage] = useState(0)
  const month = mode.startsWith('dayGrid') || mode.startsWith('multiMonth')
  const week = mode.endsWith('Week') && !mode.startsWith('list')
  const span = month ? 0 : week ? 7 : mode.endsWith('Day') ? 1 : days
  const weekStart = (d: Date) => add(d, -((d.getDay() - firstDay + 7) % 7))

  const first = new Date(today.getFullYear(), today.getMonth() + (month ? page : 0), 1)
  const start = month ? weekStart(first) : add(week ? weekStart(today) : today, page * span)
  const monthDays = new Date(first.getFullYear(), first.getMonth() + 1, 0).getDate()
  const count = month ? Math.ceil((((first.getDay() - firstDay + 7) % 7) + monthDays) / 7) * 7 : span
  const shown = Array.from({ length: count }, (_, i) => add(start, i))

  const now = day(today)
  const on = (d: Date) => {
    const key = day(d)
    const own = data.events.filter((e) => e.date === key)
    if (!overdueOnToday || key !== now) return own
    return [...data.events.filter((e) => e.date < now && !e.done && (e.kind === 'due' || e.kind === 'scheduled')).map((e) => ({ ...e, overdue: true })), ...own]
  }
  const title = month ? first.toLocaleDateString('en', { month: 'long', year: 'numeric' }) : `${label(shown[0])} to ${label(shown[shown.length - 1])}`
  const list = mode.startsWith('list')

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" className={BUTTON} onClick={() => setPage(page - 1)}>
          Previous
        </button>
        <button type="button" className={BUTTON} onClick={() => setPage(0)}>
          Today
        </button>
        <button type="button" className={BUTTON} onClick={() => setPage(page + 1)}>
          Next
        </button>
        <span className="text-[12px] text-fg-2">{title}</span>
        <span className="text-[11px] text-fg-3">
          {data.events.length} dated {data.events.length === 1 ? 'entry' : 'entries'} in all
        </span>
      </div>
      {list ? (
        <div className="space-y-2 text-[12.5px]">
          {shown.every((d) => !on(d).length) && <p className="text-fg-3">Nothing on these days.</p>}
          {shown
            .filter((d) => on(d).length)
            .map((d) => (
              <section key={day(d)} aria-label={label(d)}>
                <h4 className="font-semibold text-fg-2">
                  {label(d)}
                  {day(d) === now && ' (today)'}
                </h4>
                <Events events={on(d)} onOpen={onOpen} />
              </section>
            ))}
        </div>
      ) : (
        <div className="grid gap-px text-[11.5px]" style={{ gridTemplateColumns: `repeat(${Math.min(count, 7)}, minmax(0, 1fr))` }}>
          {shown.map((d) => (
            <div key={day(d)} className={`min-h-[72px] rounded border p-1 ${day(d) === now ? 'border-accent' : 'border-line'}`}>
              <div className={month && d.getMonth() !== first.getMonth() ? 'text-fg-4' : 'text-fg-3'}>{label(d)}</div>
              <Events events={on(d)} onOpen={onOpen} />
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
