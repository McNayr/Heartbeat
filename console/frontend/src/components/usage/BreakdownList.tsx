import type { ReactNode } from 'react'
import { cn } from '../../lib/cn'
import { Section } from '../chrome/Section'
import { storeNames } from '../value/value'
import { fmtInt, fmtPct, fmtTokens, fmtUsd } from './format'

export interface BreakdownItem {
  key: string
  label: ReactNode
  sessions: number
  tokens_total: number
  estimated_cost_usd: number | null
  share_pct?: number
}

/**
 * Compact ranked list (sessions · tokens · cost · share bar) used for the per-source and per-profile splits.
 * `unread`: the stores that could not be read; a share of all tokens is then not known.
 */
export function BreakdownList({ title, items, empty, unread, 'data-testid': testId }: { title: string; items: BreakdownItem[]; empty: string; unread: string[]; 'data-testid'?: string }) {
  const unknownShare = unread.length > 0 ? `Share of tokens unknown: ${storeNames(unread)} could not be read in full` : null
  const max = Math.max(1, ...items.map((i) => i.tokens_total))
  return (
    <Section title={title} data-testid={testId} hint={<span className="font-mono">{items.length}</span>}>
      {items.length === 0 ? (
        <p className="px-4 pb-3 text-[11.5px] text-fg-4">{empty}</p>
      ) : (
        <ul className="divide-y divide-line">
          {items.map((it) => (
            <li key={it.key} data-testid="breakdown-row" className="grid grid-cols-[minmax(0,1fr)_56px_72px_80px] items-center gap-2 px-4 py-1.5 text-[11.5px]">
              <span className="flex min-w-0 flex-col gap-1">
                <span className="flex min-w-0 items-center gap-2 text-fg">{it.label}</span>
                <span className="h-1 w-full overflow-hidden rounded-full bg-tint/[0.05]" aria-hidden>
                  <span className="block h-full rounded-full bg-accent/70" style={{ width: `${(it.tokens_total / max) * 100}%` }} />
                </span>
              </span>
              <span className="text-right font-mono text-fg-3 tabular-nums" title="sessions">
                {fmtInt(it.sessions)}
              </span>
              <span className="text-right font-mono text-fg-2 tabular-nums" title="tokens">
                {fmtTokens(it.tokens_total)}
              </span>
              <span className={cn('text-right font-mono tabular-nums', it.estimated_cost_usd == null ? 'text-fg-4' : 'text-fg')} title={unknownShare ?? (it.share_pct != null ? `${fmtPct(it.share_pct)} of tokens` : undefined)}>
                {fmtUsd(it.estimated_cost_usd)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Section>
  )
}
