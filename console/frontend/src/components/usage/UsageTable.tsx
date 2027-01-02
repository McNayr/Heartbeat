import type { UsageModelRow } from '../../api/types'
import { cn } from '../../lib/cn'
import { ModelValueCells } from '../value/cells'
import { storeNames, weekWords, type UsageValue } from '../value/value'
import { STORE_LABEL, fmtInt, fmtPct, fmtTokens, fmtUsd, modelColor } from './format'

const NUM = 'px-2 py-1.5 text-right font-mono text-[11.5px] tabular-nums'

interface UsageTableProps {
  rows: UsageModelRow[]
  order: string[]
  /** The days `rows` cover (`windowDates`). */
  dates: string
  /** The stores the reading of `rows` could not read: a model without a row may have used tokens there. */
  unread: string[]
  /** The reading of `rows` failed to refresh or is old: a model without a row may have used tokens since. */
  notCurrent: boolean
  /** GET /api/usage/value; undefined while it is being read, and when that failed. */
  value: UsageValue | undefined
  valueLoading: boolean
}

/**
 * Per model × provider × store: sessions, total tokens, est. cost (n/a when the store has no pricing), share of the
 * window. Calls and tokens by kind are in the records the stat tiles open (`records.ts`).
 * The two value columns are per model over all its stores, and cover their own days, whatever window is chosen. So they
 * stand on a model's first row only, and a model with a figure but no tokens in the window gets a row of its own at the
 * end.
 */
export function UsageTable({ rows, order, dates, unread, notCurrent, value, valueLoading }: UsageTableProps) {
  const valueOnly = (value?.by_model ?? []).filter((v) => !rows.some((r) => r.model === v.key))
  return (
    <div className="glass overflow-x-auto rounded-panel">
      <table className="w-full border-collapse text-[12px]" aria-label="Usage by model">
        <thead>
          <tr className="text-[11px] text-fg-3">
            <th className="px-3 py-2 text-left font-medium">Model</th>
            <th className="px-2 py-2 text-left font-medium">Tokens {weekWords(value)}, against the week before, all stores</th>
            <th className="px-2 py-2 text-left font-medium">Tokens per result, last {value?.results_days ?? 28} days, all stores</th>
            <th className="px-2 py-2 text-left font-medium">Provider</th>
            <th className="px-2 py-2 text-left font-medium">Store</th>
            <th className={cn(NUM, 'font-sans font-medium')}>Sessions, {dates}</th>
            <th className={cn(NUM, 'font-sans font-medium')}>Total, {dates}</th>
            <th className={cn(NUM, 'font-sans font-medium')}>Est. cost</th>
            <th className="w-[140px] px-3 py-2 text-left font-medium">Share</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr
              key={`${r.source}/${r.provider}/${r.model}`}
              data-testid="usage-model-row"
              data-source={r.source}
              className="border-t border-line transition-colors duration-150 hover:bg-tint/[0.03]"
            >
              <td className="max-w-[280px] px-3 py-1.5">
                <span className="flex items-center gap-2">
                  <span aria-hidden className="inline-block size-2 shrink-0 rounded-[2px]" style={{ background: modelColor(r.model, order) }} />
                  <span className="truncate font-mono text-[11.5px] text-fg" title={r.model}>
                    {r.model}
                  </span>
                </span>
              </td>
              {rows.findIndex((other) => other.model === r.model) === i ? (
                <ModelValueCells model={r.model} value={value} loading={valueLoading} />
              ) : (
                <td colSpan={2} className="px-2 py-1.5 text-[11.5px] text-fg-3">
                  Same model, shown above
                </td>
              )}
              <td className="px-2 py-1.5 text-fg-2">{r.provider}</td>
              <td className="px-2 py-1.5 text-fg-3">{STORE_LABEL[r.source] ?? r.source}</td>
              <td className={NUM}>{fmtInt(r.sessions)}</td>
              <td className={cn(NUM, 'text-fg')}>{fmtTokens(r.tokens_total)}</td>
              <td
                data-testid="cost"
                className={cn(NUM, r.estimated_cost_usd == null ? 'text-fg-4' : 'text-fg')}
                title={r.estimated_cost_usd == null ? 'No pricing in this store — cost is not estimated' : 'Estimated by Hermes'}
              >
                {fmtUsd(r.estimated_cost_usd)}
              </td>
              <td data-testid="share" className="px-3 py-1.5">
                {unread.length > 0 ? (
                  // the tokens of all stores are the whole, so any unread store leaves every share too high
                  <span className="font-mono text-[11px] text-fg-3">unknown</span>
                ) : (
                  <span className="flex items-center gap-2">
                    <span className="h-1.5 w-16 overflow-hidden rounded-full bg-tint/[0.06]" aria-hidden>
                      <span className="block h-full rounded-full" style={{ width: `${Math.min(100, r.share_pct)}%`, background: modelColor(r.model, order) }} />
                    </span>
                    <span className="font-mono text-[11px] text-fg-2 tabular-nums">{fmtPct(r.share_pct)}</span>
                  </span>
                )}
              </td>
            </tr>
          ))}
          {valueOnly.map((v) => (
            <tr key={`value/${v.key}`} data-testid="usage-value-only-row" className="border-t border-line transition-colors duration-150 hover:bg-tint/[0.03]">
              <td className="max-w-[280px] px-3 py-1.5">
                <span className="block truncate font-mono text-[11.5px] text-fg" title={v.name}>
                  {v.name}
                </span>
              </td>
              <ModelValueCells model={v.key} value={value} loading={valueLoading} />
              <td colSpan={6} className="px-2 py-1.5 text-[11.5px] text-fg-3">
                {notCurrent
                  ? 'Tokens in the chosen window unknown: the usage reading is not current'
                  : unread.length > 0
                    ? `Tokens in the chosen window: unknown. ${storeNames(unread)} could not be read in full.`
                    : 'No tokens in the chosen window'}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
