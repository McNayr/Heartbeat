/** When Master Control last checked in, when it will next, and the last recorded check results. */
import type { TodayHealth } from '../../api/today'
import { absoluteTime, relativeTime } from '../../lib/time'
import { isoOf } from '../today/time'
import { Details } from '../work/Lists'

export function Checks({ health }: { health: TodayHealth }) {
  const { tick, checks } = health
  const last = isoOf(tick.last_run)
  const next = isoOf(tick.next_run)
  return (
    <section aria-label="Check-ins and tests" className="rounded-panel border border-line px-3 py-2 text-[12px] text-fg-3">
      <h2 className="mb-1 text-micro text-fg-2">Check-ins and tests</h2>
      {health.orchestrator_set_up === false ? (
        <p>Chat and self-check are not set up.</p>
      ) : (
        <>
          <p title={last ? absoluteTime(last) : undefined}>
            Last check-in <span className="text-fg-2">{last ? relativeTime(last) : 'unknown'}</span>
          </p>
          <p title={next ? absoluteTime(next) : undefined}>
            Next check-in <span className="text-fg-2">{next ? relativeTime(next) : 'not scheduled or unknown'}</span>
          </p>
        </>
      )}
      <p>
        Backend checks: <span className="text-fg-2">{checks.backend || 'not reported'}</span>
      </p>
      <p>
        Frontend checks: <span className="text-fg-2">{checks.frontend || 'not reported'}</span>
      </p>
      {tick.last_summary && <Details lines={[tick.last_summary]} />}
    </section>
  )
}
