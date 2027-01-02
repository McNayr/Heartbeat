/** Formatting + shaping helpers for the Usage view (pure, unit-testable). */
import type { UsageDayRow, UsageModelRow, UsageResponse } from '../../api/types'

/** 580610885 → "580.6M", 12300 → "12.3k", 950 → "950", 1.38e9 → "1.38B". */
export function fmtTokens(n: number | null | undefined): string {
  if (n == null || !Number.isFinite(n)) return '—'
  const abs = Math.abs(n)
  if (abs >= 1e9) return `${(n / 1e9).toFixed(2)}B`
  if (abs >= 1e6) return `${(n / 1e6).toFixed(1)}M`
  if (abs >= 1e3) return `${(n / 1e3).toFixed(1)}k`
  return String(Math.round(n))
}

export function fmtInt(n: number | null | undefined): string {
  if (n == null || !Number.isFinite(n)) return '—'
  return Math.round(n).toLocaleString('en-US')
}

/** null = the store carries no pricing; shown as "n/a", never as $0. */
export function fmtUsd(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return 'n/a'
  return `$${v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

export function fmtPct(v: number | null | undefined, digits = 1): string {
  if (v == null || !Number.isFinite(v)) return '—'
  return `${v.toFixed(digits)}%`
}

/** Sum costs where known; null when no row carried an estimate. */
export function sumCost(rows: { estimated_cost_usd: number | null }[]): number | null {
  let total: number | null = null
  for (const r of rows) if (r.estimated_cost_usd != null) total = (total ?? 0) + r.estimated_cost_usd
  return total
}

/** Every local calendar day from `start` to `end` inclusive (YYYY-MM-DD, computed in UTC to avoid DST drift). */
export function dayRange(start: string | undefined, end: string | undefined, fallbackDays: number): string[] {
  const endDate = end ? new Date(`${end}T00:00:00Z`) : new Date(new Date().toISOString().slice(0, 10) + 'T00:00:00Z')
  if (Number.isNaN(endDate.getTime())) return []
  let startDate = start ? new Date(`${start}T00:00:00Z`) : null
  if (!startDate || Number.isNaN(startDate.getTime())) startDate = new Date(endDate.getTime() - (fallbackDays - 1) * 86_400_000)
  const out: string[] = []
  for (let t = startDate.getTime(); t <= endDate.getTime(); t += 86_400_000) out.push(new Date(t).toISOString().slice(0, 10))
  return out
}

export interface DayColumn {
  date: string
  total: number
  cost: number | null
  segments: { model: string; tokens: number; cost: number | null }[]
}

/** One column per day of the window; segments ordered like `modelOrder` (largest share first). */
export function buildColumns(usage: UsageResponse, modelOrder: string[]): DayColumn[] {
  const byDate = new Map<string, UsageDayRow[]>()
  for (const row of usage.by_day) {
    const list = byDate.get(row.date) ?? []
    list.push(row)
    byDate.set(row.date, list)
  }
  const rank = new Map(modelOrder.map((m, i) => [m, i]))
  return dayRange(usage.window_start, usage.window_end, usage.window_days).map((date) => {
    const rows = [...(byDate.get(date) ?? [])].sort((a, b) => (rank.get(a.model) ?? 999) - (rank.get(b.model) ?? 999))
    return {
      date,
      total: rows.reduce((s, r) => s + r.tokens_total, 0),
      cost: sumCost(rows),
      segments: rows.map((r) => ({ model: r.model, tokens: r.tokens_total, cost: r.estimated_cost_usd })),
    }
  })
}

/** Models ordered by window share (then by name) — drives colours and stacking order. */
export function modelOrder(usage: UsageResponse): string[] {
  const totals = new Map<string, number>()
  for (const m of usage.by_model) totals.set(m.model, (totals.get(m.model) ?? 0) + m.tokens_total)
  for (const d of usage.by_day) if (!totals.has(d.model)) totals.set(d.model, 0)
  return [...totals.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).map(([m]) => m)
}

/** Distinct, muted hues drawn from the console tokens; the hot attention red is deliberately absent. */
export const MODEL_PALETTE = [
  'var(--color-accent)',
  'var(--color-running)',
  'var(--color-active)',
  'var(--color-unranked)',
  'var(--color-review)',
  'var(--color-ready)',
  'var(--color-done)',
  'var(--color-tool)',
  'var(--color-paused)',
  'var(--color-unknown)',
]

export function modelColor(model: string, order: string[]): string {
  const i = order.indexOf(model)
  return MODEL_PALETTE[(i < 0 ? order.length : i) % MODEL_PALETTE.length]!
}

/** "hermes:subagent" → { store: "hermes", label: "subagent" }; "claude_code" → { store, label: "Claude Code" }. */
export function sourceParts(source: string): { store: string; label: string } {
  const [store, rest] = source.split(':', 2)
  if (store === 'hermes') return { store: 'hermes', label: rest ?? 'hermes' }
  if (store === 'claude_code') return { store: 'claude_code', label: 'Claude Code' }
  if (store === 'codex') return { store: 'codex', label: 'Codex' }
  return { store: store ?? source, label: rest ?? source }
}

export const STORE_LABEL: Record<string, string> = { hermes: 'Hermes', claude_code: 'Claude Code', codex: 'Codex', antigravity: 'Antigravity' }

export function todayTotals(usage: UsageResponse): { tokens: number; cost: number | null; date: string | null } {
  const date = usage.window_end ?? null
  const rows = date ? usage.by_day.filter((d) => d.date === date) : []
  return { tokens: rows.reduce((s, r) => s + r.tokens_total, 0), cost: sumCost(rows), date }
}

export function totalsOf(rows: UsageModelRow[]): number {
  return rows.reduce((s, r) => s + r.tokens_total, 0)
}

/** "Oct 31 – Nov 6" for the header. */
export function windowLabel(start: string | undefined, end: string | undefined): string {
  const fmt = (d: string) => {
    const t = new Date(`${d}T00:00:00Z`)
    return Number.isNaN(t.getTime()) ? d : t.toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' })
  }
  if (start && end) return start === end ? fmt(end) : `${fmt(start)} – ${fmt(end)}`
  return end ? fmt(end) : ''
}

/** The calendar days the window's figures cover; how many there are when the backend did not name them. */
export function windowDates(usage: UsageResponse): string {
  if (usage.window_start && usage.window_end) return windowLabel(usage.window_start, usage.window_end)
  return `${usage.window_days} calendar day${usage.window_days === 1 ? '' : 's'}`
}
