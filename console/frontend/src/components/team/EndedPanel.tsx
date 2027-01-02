/** What ended in the last hours the company keeps, problems first. */
import { useState } from 'react'
import type { Office } from '../../api/types'
import { cn } from '../../lib/cn'
import { useUrlPatch } from '../../lib/urlState'
import { ShowInHerdrButton } from '../office/ShowInHerdr'
import type { Run } from '../runs/runsModel'
import { lostEnd, runTitle, runWho } from './teamModel'
import { More, Panel } from './WaitingPanel'

const LIMIT = 5

interface Props {
  runs: Run[]
  office: Office | undefined
  hours: number
  complete: boolean
  /** Something is blocked, so an empty list is not worded as a quiet window. */
  blocked: boolean
  disabled: boolean
}

export function EndedPanel({ runs, office, hours, complete, blocked, disabled }: Props) {
  const [all, setAll] = useState(false)
  const patch = useUrlPatch()
  const problems = runs.filter((r) => r.state === 'error').length
  const finished = runs.length - problems
  const within = `in the last ${hours} hours`
  // A failure with no end time cannot be said to be inside the window.
  const title = runs.some(lostEnd)
    ? `${problems} ended with a problem${finished ? `, ${finished} finished ${within}` : ''}`
    : problems
      ? `${problems} ended with a problem${finished ? `, ${finished} finished` : ''} ${within}`
      : finished
        ? `${finished} finished ${within}`
        : `Finished ${within}`
  const empty = !complete ? 'None found in what could be read.' : blocked ? 'No finished job to list.' : `Nothing finished ${within}.`
  const shown = all ? runs : runs.slice(0, LIMIT)
  return (
    <Panel title={title}>
      {runs.length === 0 && <p className="text-[12.5px] text-fg-3">{empty}</p>}
      <ul className="space-y-2">
        {shown.map((run) => {
          const who = runWho(run, office)
          return (
            <li key={run.id} data-testid="ended-item">
              <p className="truncate text-[13px] text-fg">
                <span className="font-medium">{who}</span> <span className="text-fg-2">{runTitle(run, who)}</span>
              </p>
              <div className="flex flex-wrap items-center gap-3">
                <span className={cn('text-[11.5px]', run.state === 'error' ? 'font-medium text-attention' : 'text-fg-3')}>{run.state === 'error' ? 'Ended with a problem' : 'Finished'}</span>
                {lostEnd(run) && <span className="text-[11.5px] text-fg-3">end time n/a</span>}
                {run.source === 'dispatch' && (
                  <button
                    type="button"
                    onClick={() => patch({ job: run.id.slice('dispatch:'.length), report: '1' })}
                    className="text-[11.5px] text-fg-3 underline underline-offset-2 hover:text-fg"
                  >
                    Read their report
                  </button>
                )}
                {run.terminal && <ShowInHerdrButton terminal={run.terminal} what={`${who}'s terminal`} disabled={disabled} />}
              </div>
            </li>
          )
        })}
      </ul>
      <More count={runs.length - shown.length} onClick={() => setAll(true)} />
    </Panel>
  )
}
