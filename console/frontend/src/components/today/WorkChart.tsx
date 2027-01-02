/** Today's finished jobs as bars by hour, the busiest one in the accent colour and labelled. */
import { Link } from 'react-router'
import type { Overview } from '../../api/overview'
import { cn } from '../../lib/cn'
import { MORE, Panel } from './Panel'

function hourWords(epoch: number): string {
  const h = new Date(epoch * 1000).getHours()
  return `${h % 12 || 12} ${h < 12 ? 'am' : 'pm'}`
}

export function WorkChart({ overview }: { overview: Overview | undefined }) {
  const total = overview?.finished_total ?? null
  const hours = overview?.work_by_hour ?? null
  const max = Math.max(0, ...(hours ?? []).map((h) => h.finished))
  const peak = max > 0 ? hours!.findIndex((h) => h.finished === max) : -1
  const busiest = hours?.[peak]
  const title =
    total == null
      ? "Could not read today's work"
      : total === 0
        ? 'No jobs finished yet today'
        : `${total === 1 ? '1 job' : `${total} jobs`} finished${busiest ? `, busiest at ${hourWords(busiest.hour)}` : ''}`
  return (
    <Panel label="Today's work" title={title}>
      {total != null && !hours && <p className="text-[12px] text-fg-3">Could not read the hours.</p>}
      {total != null && hours && hours.length > 0 && (
        <div role="img" aria-label={`Jobs finished by hour: ${hours.map((h) => `${hourWords(h.hour)}: ${h.finished}`).join(', ')}`}>
          <div className="flex h-24 items-end gap-px pt-4">
            {hours.map((h, i) => (
              <span key={h.hour} className="relative flex h-full min-w-0 flex-1 items-end">
                <span className={cn('w-full rounded-t-sm', i === peak ? 'bg-accent' : 'bg-tint/25')} style={{ height: max ? `${(100 * h.finished) / max}%` : 0 }} />
                {i === peak && <span className="absolute -top-4 left-1/2 -translate-x-1/2 text-[11px] tabular-nums text-fg">{h.finished}</span>}
              </span>
            ))}
          </div>
          <p className="flex justify-between text-[11px] text-fg-3">
            <span>{hourWords(hours[0]!.hour)}</span>
            <span>{hourWords(hours[hours.length - 1]!.hour)}</span>
          </p>
        </div>
      )}
      <Link to="/office" className={MORE}>
        Finished work in the Office
      </Link>
    </Panel>
  )
}
