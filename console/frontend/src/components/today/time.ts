import type { Stamp } from '../../api/today'

/** A contract stamp as an ISO string (what lib/time takes), or null. */
export function isoOf(at: Stamp | null): string | null {
  if (at == null) return null
  const d = new Date(typeof at === 'number' ? at * 1000 : at)
  return Number.isNaN(d.getTime()) ? null : d.toISOString()
}

/** "under 1m", "12m", "3h 5m", "2d": how long someone has been at it. */
export function duration(since: Stamp | null, now: number = Date.now()): string | null {
  const iso = isoOf(since)
  if (iso == null) return null
  const minutes = Math.floor(Math.max(0, now - Date.parse(iso)) / 60_000)
  if (minutes < 1) return 'under 1m'
  if (minutes < 60) return `${minutes}m`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return minutes % 60 ? `${hours}h ${minutes % 60}m` : `${hours}h`
  return `${Math.floor(hours / 24)}d`
}
