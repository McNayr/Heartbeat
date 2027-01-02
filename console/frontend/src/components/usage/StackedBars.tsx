import { useMemo } from 'react'
import type { UsageResponse } from '../../api/types'
import { cn } from '../../lib/cn'
import { storeNames } from '../value/value'
import { buildColumns, fmtTokens, fmtUsd, modelColor, modelOrder } from './format'

/**
 * Stacked bars per day by model. Hand-rolled with flex columns instead of SVG: it scales with the
 * container, needs no measuring, and every segment is a real element with a tooltip.
 */
export function StackedBars({ usage, notCurrent }: { usage: UsageResponse; notCurrent: boolean }) {
  const order = useMemo(() => modelOrder(usage), [usage])
  const columns = useMemo(() => buildColumns(usage, order), [usage, order])
  const max = Math.max(1, ...columns.map((c) => c.total))
  const labelEvery = columns.length > 45 ? 10 : columns.length > 14 ? 5 : 1
  const gridlines = [0.25, 0.5, 0.75, 1]
  const unread = usage.unread?.length ? `${storeNames(usage.unread)} could not be read in full` : null
  // A day with nothing read is not a day with nothing used while a store is unread. A reading that is not current also
  // does not know the rest of its last day (every day, when it does not name that one); the days before it were over.
  const none = (date: string) =>
    notCurrent && (!usage.window_end || date === usage.window_end)
      ? 'usage unknown: the usage reading is not current'
      : unread
        ? `usage unknown: ${unread}`
        : 'no usage'
  const short = unread ? ` · may be short: ${unread}` : ''
  const legendModels = order.filter((m) => usage.by_day.some((d) => d.model === m))

  return (
    <div className="flex min-h-0 flex-col gap-2">
      <div className="relative flex h-[200px] gap-3 pt-2" data-testid="usage-chart" role="img" aria-label={`Tokens per day for ${columns.length} days, stacked by model`}>
        <div className="relative w-12 shrink-0 font-mono text-[10px] text-fg-4" aria-hidden>
          {gridlines.map((g) => (
            <span key={g} className="absolute right-0 translate-y-1/2" style={{ bottom: `${g * 100}%` }}>
              {fmtTokens(max * g)}
            </span>
          ))}
          <span className="absolute right-0 bottom-0 translate-y-1/2">0</span>
        </div>
        <div className="relative min-w-0 flex-1">
          {gridlines.map((g) => (
            <div key={g} aria-hidden className="pointer-events-none absolute right-0 left-0 border-t border-line" style={{ bottom: `${g * 100}%` }} />
          ))}
          <div aria-hidden className="pointer-events-none absolute right-0 bottom-0 left-0 border-t border-line-strong" />
          <div className="absolute inset-0 flex items-end gap-[3px]">
            {columns.map((col) => (
              <div
                key={col.date}
                data-testid="chart-day"
                data-date={col.date}
                className="group relative flex h-full min-w-0 flex-1 flex-col-reverse justify-start"
                title={col.total ? `${col.date} · ${fmtTokens(col.total)} tokens · ${fmtUsd(col.cost)}${short}` : `${col.date} · ${none(col.date)}`}
              >
                {col.segments.map((s) => (
                  <div
                    key={s.model}
                    data-testid="chart-segment"
                    data-model={s.model}
                    className="w-full min-h-px opacity-90 transition-opacity duration-150 first:rounded-b-[2px] last:rounded-t-[2px] group-hover:opacity-100"
                    style={{ height: `${(s.tokens / max) * 100}%`, background: modelColor(s.model, order) }}
                    title={`${s.model} · ${col.date} · ${fmtTokens(s.tokens)} tokens · ${fmtUsd(s.cost)}${short}`}
                  />
                ))}
              </div>
            ))}
          </div>
        </div>
      </div>
      <div className="ml-[60px] flex gap-[3px] font-mono text-[10px] text-fg-4" aria-hidden>
        {columns.map((col, i) => (
          <span key={col.date} className="flex min-w-0 flex-1 justify-center overflow-visible">
            <span className={cn('shrink-0 whitespace-nowrap', i % labelEvery !== 0 && columns.length > 1 && 'invisible')}>{col.date.slice(5)}</span>
          </span>
        ))}
      </div>
      <ul data-testid="chart-legend" className="ml-[60px] flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-fg-2">
        {legendModels.map((m) => (
          <li key={m} className="flex items-center gap-1.5">
            <span aria-hidden className="inline-block size-2 rounded-[2px]" style={{ background: modelColor(m, order) }} />
            <span className="font-mono">{m}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}
