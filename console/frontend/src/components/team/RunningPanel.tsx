/** What is running now, each with how long it has run. */
import { useState } from 'react'
import type { Office } from '../../api/types'
import { MASTER_CONTROL } from '../../lib/names'
import { openAsk } from '../ask/askStore'
import { chiefOfStaff, formatMinutes } from '../office/office'
import { ShowInHerdrButton } from '../office/ShowInHerdr'
import { isStalled, type Run } from '../runs/runsModel'
import { runMinutes, runTitle, runWho } from './teamModel'
import { More, Panel } from './WaitingPanel'

const LIMIT = 8

interface Props {
  runs: Run[]
  office: Office | undefined
  now: number
  /** Every source was read, so an empty list means nothing runs. */
  complete: boolean
  disabled: boolean
}

function askAbout(run: Run, office: Office | undefined) {
  const person = office?.staff.find((s) => s.name === run.who)
  if (!person || chiefOfStaff(office!)?.slug === person.slug) return null
  return () => openAsk({ about: { title: person.name, link: `/team?pane=office&staff=${encodeURIComponent(person.slug)}` }, draft: `About ${person.name}: ` })
}

export function RunningPanel({ runs, office, now, complete, disabled }: Props) {
  const [all, setAll] = useState(false)
  const longest = Math.max(1, ...runs.map((r) => runMinutes(r, now) ?? 0))
  const shown = all ? runs : runs.slice(0, LIMIT)
  return (
    <Panel title={runs.length ? `${runs.length} ${runs.length === 1 ? 'is' : 'are'} running` : 'Running'}>
      {runs.length === 0 && <p className="text-[12.5px] text-fg-3">{complete ? 'No agent is running right now.' : 'None found in what could be read.'}</p>}
      <ul className="space-y-2.5">
        {shown.map((run) => {
          const who = runWho(run, office)
          const minutes = runMinutes(run, now)
          const ask = who === MASTER_CONTROL ? null : askAbout(run, office)
          return (
            <li key={run.id} data-testid="running-item">
              <div className="flex items-baseline justify-between gap-3">
                <p className="min-w-0 truncate text-[13px] text-fg">
                  <span className="font-medium">{who}</span> <span className="text-fg-2">{runTitle(run, who)}</span>
                </p>
                <span className="shrink-0 text-[11.5px] text-fg-3">{minutes == null ? 'n/a' : formatMinutes(minutes)}</span>
              </div>
              <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-tint/[0.06]" aria-hidden>
                <div className="h-full rounded-full bg-active" style={{ width: `${Math.round(((minutes ?? 0) / longest) * 100)}%` }} />
              </div>
              {isStalled(run, now) && <p className="mt-0.5 text-[11.5px] font-medium text-unranked">May be stalled: no recent activity.</p>}
              <div className="mt-1 flex flex-wrap items-center gap-3">
                {run.terminal && <ShowInHerdrButton terminal={run.terminal} what={`${who}'s terminal`} disabled={disabled} />}
                {ask && (
                  <button type="button" onClick={ask} className="text-[11.5px] text-fg-3 underline underline-offset-2 hover:text-fg">
                    Ask {MASTER_CONTROL} about {who}
                  </button>
                )}
              </div>
            </li>
          )
        })}
      </ul>
      <More count={runs.length - shown.length} onClick={() => setAll(true)} />
    </Panel>
  )
}
