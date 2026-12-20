import type { UsageModelRow } from '../../api/types'
import { cn } from '../../lib/cn'
import { STORE_LABEL, fmtInt, fmtPct, fmtTokens, fmtUsd, modelColor } from './format'

const NUM = 'px-2 py-1.5 text-right font-mono text-[11.5px] tabular-nums'

/** Per model × provider × store: tokens by kind, est. cost (n/a when the store has no pricing), share of the window. */
export function UsageTable({ rows, order }: { rows: UsageModelRow[]; order: string[] }) {
  return (
    <div className="glass overflow-x-auto rounded-panel">
      <table className="w-full border-collapse text-[12px]" aria-label="Usage by model">
        <thead>
          <tr className="text-[11px] text-fg-3">
            <th className="px-3 py-2 text-left font-medium">Model</th>
            <th className="px-2 py-2 text-left font-medium">Provider</th>
            <th className="px-2 py-2 text-left font-medium">Store</th>
            <th className={cn(NUM, 'font-sans font-medium')}>Sessions</th>
            <th className={cn(NUM, 'font-sans font-medium')}>Calls</th>
            <th className={cn(NUM, 'font-sans font-medium')}>In</th>
            <th className={cn(NUM, 'font-sans font-medium')}>Out</th>
            <th className={cn(NUM, 'font-sans font-medium')}>Cache read</th>
            <th className={cn(NUM, 'font-sans font-medium')}>Cache write</th>
            <th className={cn(NUM, 'font-sans font-medium')}>Reasoning</th>
            <th className={cn(NUM, 'font-sans font-medium')}>Total</th>
            <th className={cn(NUM, 'font-sans font-medium')}>Est. cost</th>
            <th className="w-[140px] px-3 py-2 text-left font-medium">Share</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr
              key={`${r.source}/${r.provider}/${r.model}`}
              data-testid="usage-model-row"
              data-source={r.source}
              className="border-t border-line transition-colors duration-150 hover:bg-white/[0.03]"
            >
              <td className="max-w-[280px] px-3 py-1.5">
                <span className="flex items-center gap-2">
                  <span aria-hidden className="inline-block size-2 shrink-0 rounded-[2px]" style={{ background: modelColor(r.model, order) }} />
                  <span className="truncate font-mono text-[11.5px] text-fg" title={r.model}>
                    {r.model}
                  </span>
                </span>
              </td>
              <td className="px-2 py-1.5 text-fg-2">{r.provider}</td>
              <td className="px-2 py-1.5 text-fg-3">{STORE_LABEL[r.source] ?? r.source}</td>
              <td className={NUM}>{fmtInt(r.sessions)}</td>
              <td className={NUM}>{fmtInt(r.api_calls)}</td>
              <td className={cn(NUM, 'text-fg-2')}>{fmtTokens(r.tokens_in)}</td>
              <td className={cn(NUM, 'text-fg-2')}>{fmtTokens(r.tokens_out)}</td>
              <td className={cn(NUM, 'text-fg-3')}>{fmtTokens(r.cache_read)}</td>
              <td className={cn(NUM, 'text-fg-3')}>{fmtTokens(r.cache_write)}</td>
              <td className={cn(NUM, 'text-fg-3')}>{fmtTokens(r.reasoning)}</td>
              <td className={cn(NUM, 'text-fg')}>{fmtTokens(r.tokens_total)}</td>
              <td
                data-testid="cost"
                className={cn(NUM, r.estimated_cost_usd == null ? 'text-fg-4' : 'text-fg')}
                title={r.estimated_cost_usd == null ? 'No pricing in this store — cost is not estimated' : 'Estimated by Hermes'}
              >
                {fmtUsd(r.estimated_cost_usd)}
              </td>
              <td className="px-3 py-1.5">
                <span className="flex items-center gap-2">
                  <span className="h-1.5 w-16 overflow-hidden rounded-full bg-white/[0.06]" aria-hidden>
                    <span className="block h-full rounded-full" style={{ width: `${Math.min(100, r.share_pct)}%`, background: modelColor(r.model, order) }} />
                  </span>
                  <span className="font-mono text-[11px] text-fg-2 tabular-nums">{fmtPct(r.share_pct)}</span>
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
