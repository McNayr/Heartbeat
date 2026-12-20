/** Time helpers — relative labels for the dense UI, absolute for tooltips. */

const MIN = 60_000
const HOUR = 60 * MIN
const DAY = 24 * HOUR

export function parseTs(iso: string | null | undefined): number | null {
  if (!iso) return null
  const t = Date.parse(iso)
  return Number.isNaN(t) ? null : t
}

/** "just now", "4m ago", "3h ago", "yesterday", "6d ago", "Oct 14", "2025-03-02" */
export function relativeTime(iso: string | null | undefined, now: number = Date.now()): string {
  const t = parseTs(iso)
  if (t == null) return '—'
  const diff = now - t
  if (diff < 0) {
    // Clock skew / scheduled timestamps.
    const ahead = -diff
    if (ahead < MIN) return 'just now'
    if (ahead < HOUR) return `in ${Math.round(ahead / MIN)}m`
    if (ahead < DAY) return `in ${Math.round(ahead / HOUR)}h`
    return `in ${Math.round(ahead / DAY)}d`
  }
  if (diff < 45_000) return 'just now'
  if (diff < HOUR) return `${Math.max(1, Math.round(diff / MIN))}m ago`
  if (diff < DAY) return `${Math.round(diff / HOUR)}h ago`
  if (diff < 2 * DAY) return 'yesterday'
  if (diff < 14 * DAY) return `${Math.round(diff / DAY)}d ago`
  const d = new Date(t)
  const sameYear = d.getFullYear() === new Date(now).getFullYear()
  if (sameYear) return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
  return d.toISOString().slice(0, 10)
}

export function absoluteTime(iso: string | null | undefined): string {
  const t = parseTs(iso)
  if (t == null) return '—'
  return new Date(t).toLocaleString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

export function shortDate(iso: string | null | undefined): string {
  const t = parseTs(iso)
  if (t == null) return '—'
  return new Date(t).toISOString().slice(0, 10)
}

export function clockTime(iso: string | null | undefined): string {
  const t = parseTs(iso)
  if (t == null) return ''
  return new Date(t).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit', second: '2-digit' })
}
