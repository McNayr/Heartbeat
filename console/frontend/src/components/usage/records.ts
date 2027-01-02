/** The rows behind each number on the Usage view (pure; the panel only draws them). */
import type { UsageModelRow, UsageResponse } from '../../api/types'
import { absoluteTime } from '../../lib/time'
import { STORE_LABEL, fmtInt, fmtTokens, fmtUsd, windowDates, windowLabel } from './format'

export const RECORD_KINDS = ['today', 'window', 'cost', 'calls', 'limit-anthropic', 'limit-codex'] as const
export type RecordKind = (typeof RECORD_KINDS)[number]

export interface UsageRecord {
  key: string
  name: string
  detail: string
  value: string
}

export interface UsageRecords {
  title: string
  note: string
  rows: UsageRecord[]
}

const NOTE = 'The usage API reports totals per model, not per session.'

const plural = (n: number, word: string) => `${fmtInt(n)} ${word}${n === 1 ? '' : 's'}`

function modelRecords(rows: UsageModelRow[], detail: (r: UsageModelRow) => string, value: (r: UsageModelRow) => string): UsageRecord[] {
  return rows.map((r) => ({
    key: `${r.source}/${r.provider}/${r.model}`,
    name: r.model,
    detail: `${r.provider} · ${STORE_LABEL[r.source] ?? r.source} · ${detail(r)}`,
    value: value(r),
  }))
}

export function usageRecords(kind: RecordKind, data: UsageResponse): UsageRecords {
  switch (kind) {
    case 'today': {
      const date = data.window_end
      return {
        title: date ? `Tokens on ${windowLabel(date, date)}` : 'Tokens today',
        note: NOTE,
        rows: data.by_day
          .filter((d) => d.date === date)
          .map((d) => ({
            key: d.model,
            name: d.model,
            detail: `${d.api_calls == null ? 'n/a' : fmtInt(d.api_calls)} API calls · ${fmtUsd(d.estimated_cost_usd)}`,
            value: fmtTokens(d.tokens_total),
          })),
      }
    }
    case 'window':
      return {
        title: `Tokens, ${windowDates(data)}`,
        note: NOTE,
        rows: modelRecords(
          [...data.by_model].sort((a, b) => b.tokens_total - a.tokens_total),
          (r) => `${fmtTokens(r.tokens_in)} in · ${fmtTokens(r.tokens_out)} out · ${fmtTokens(r.cache_read)} cache read · ${fmtTokens(r.cache_write)} cache write`,
          (r) => fmtTokens(r.tokens_total),
        ),
      }
    case 'cost':
      return {
        title: 'Estimated cost',
        note: `${NOTE} n/a means the store has no pricing; it is not counted as zero.`,
        rows: modelRecords(
          [...data.by_model].sort((a, b) => (b.estimated_cost_usd ?? -1) - (a.estimated_cost_usd ?? -1)),
          (r) => `${plural(r.sessions, 'session')} · ${fmtTokens(r.tokens_total)} tokens`,
          (r) => fmtUsd(r.estimated_cost_usd),
        ),
      }
    case 'calls':
      return {
        title: 'API calls',
        note: NOTE,
        rows: modelRecords(
          [...data.by_model].sort((a, b) => b.api_calls - a.api_calls),
          (r) => `${plural(r.sessions, 'session')} · ${fmtTokens(r.reasoning)} reasoning tokens`,
          (r) => fmtInt(r.api_calls),
        ),
      }
    case 'limit-anthropic':
    case 'limit-codex': {
      const id = kind === 'limit-anthropic' ? 'anthropic' : 'codex'
      const name = id === 'anthropic' ? 'Anthropic' : 'Codex'
      const block = data.rate_limits[id]
      const windows = !block ? [] : block.windows.length ? block.windows : [{ name: 'weekly', used_percent: block.weekly_pct_used, resets_at: block.resets_at }]
      return {
        title: `${name} limit reading`,
        note: `Reported by hermes-bag${block?.source ? ` from ${block.source}` : ''} · observed ${block?.observed_at ? absoluteTime(block.observed_at) : 'n/a'}${block?.stale ? ' · old' : ''}`,
        rows: windows.map((w) => ({
          key: w.name,
          name: w.name,
          detail: `resets ${w.resets_at ? absoluteTime(w.resets_at) : 'n/a'}`,
          value: w.used_percent == null ? 'n/a' : `${Math.round(w.used_percent)}% used`,
        })),
      }
    }
  }
}
