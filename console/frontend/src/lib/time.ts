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

/**
 * When a reading was taken: "3:42 PM EST", or "Jan 2, 3:42 PM EST" when that is not today or `date` asks for it. Day and
 * time are in the browser's zone, which may not be the Console's, so it names it. Always US English, so that a page never
 * names one zone in two ways.
 * Takes an ISO string or epoch milliseconds; null when there is no readable time.
 */
export function zonedTime(at: string | number | null | undefined, { date = false }: { date?: boolean } = {}): string | null {
  const t = typeof at === 'number' ? at : parseTs(at)
  if (t == null || Number.isNaN(t)) return null
  const d = new Date(t)
  const otherDay = d.toDateString() !== new Date().toDateString()
  return d.toLocaleString('en-US', {
    ...((date || otherDay) && { month: 'short', day: 'numeric' }),
    hour: 'numeric',
    minute: '2-digit',
    timeZoneName: 'short',
  })
}
