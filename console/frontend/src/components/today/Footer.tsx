/** Weekly usage, then services and the self-check only when something is wrong or unknown. */
import { Link } from 'react-router'
import type { Today } from '../../api/today'
import { isoOf } from './time'

/** A next run this far in the past did not happen. */
const OVERDUE_MS = 15 * 60_000

/** What is wrong or unknown about the services and the self-check; [] = nothing to report. The chat gateway and the
 * self-check of a machine without an orchestrator are not set up, which is not a trouble. */
export function troubles(data: Today): string[] {
  const { services, tick } = data.health
  const chief = data.health.orchestrator_set_up !== false
  const found: string[] = []
  for (const [key, name] of [['console', 'Console'], ['gateway', 'Chat gateway']] as const) {
    if (key === 'gateway' && !chief) continue
    if (services[key] !== true) found.push(services[key] === false ? `${name} is down` : `${name} status unknown`)
  }
  if (!chief) return found
  const next = isoOf(tick.next_run)
  const now = Date.parse(isoOf(data.generated_at) ?? '') || Date.now()
  if (!isoOf(tick.last_run)) found.push('Last self-check unknown')
  if (!next) found.push('Next self-check not scheduled or unknown')
  else if (now - Date.parse(next) > OVERDUE_MS) found.push('Self-check is overdue')
  return found
}

export function Footer({ data }: { data: Today | undefined }) {
  const pct = data?.health.usage.weekly_pct ?? null
  const resets = isoOf(data?.health.usage.resets_at ?? null)
  return (
    <div role="group" aria-label="Status" className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-line pt-2 text-[11.5px] text-fg-3">
      {!data && <span>Could not read usage or services</span>}
      {data && (
        <Link to="/usage" className="flex items-center gap-2 hover:text-fg">
          <span>Weekly usage {pct == null ? 'unknown' : `${Math.round(pct)}%`}</span>
          {pct != null && (
            <span role="meter" aria-label="Weekly usage" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(pct)} className="block h-1.5 w-24 overflow-hidden rounded-full bg-tint/10">
              <span className="block h-full bg-tint/40" style={{ width: `${Math.max(0, Math.min(100, pct))}%` }} />
            </span>
          )}
          {resets && <span>resets {new Date(resets).toLocaleDateString('en-US', { weekday: 'long' })}</span>}
        </Link>
      )}
      {data?.health.orchestrator_set_up === false && <span>Chat and self-check are not set up.</span>}
      {data && troubles(data).length > 0 && <span className="text-[12.5px] text-attention">Note: {troubles(data).join('. ')}.</span>}
      <nav aria-label="More detail" className="ml-auto flex gap-3">
        <Link to="/office" className="hover:text-fg">Office</Link>
        <Link to="/board" className="hover:text-fg">Board</Link>
        <Link to="/activity" className="hover:text-fg">Activity</Link>
      </nav>
    </div>
  )
}
