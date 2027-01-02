/**
 * When this browser last looked at the briefing. A look within VISIT_GAP_S of the last one is the same visit (a reload
 * or a walk to another page keeps the same report); after that, the report starts where the last look ended.
 * Times are epoch seconds.
 */
export const VISIT_KEY = 'heartbeat.briefing.visit'
export const VISIT_GAP_S = 30 * 60

interface Visit {
  since: number
  seen: number
}

function stored(): Visit | null {
  try {
    const raw = JSON.parse(localStorage.getItem(VISIT_KEY) ?? 'null') as Partial<Visit> | null
    return raw && Number.isFinite(raw.since) && Number.isFinite(raw.seen) ? (raw as Visit) : null
  } catch {
    return null // storage off or garbled: treated as a first visit
  }
}

/** Where the report should start; null on a first visit. */
export function sinceFor(now: number = Date.now() / 1000): number | null {
  const last = stored()
  if (!last) return null
  return now - last.seen > VISIT_GAP_S ? last.seen : last.since
}

export function markSeen(since: number, seen: number): void {
  try {
    localStorage.setItem(VISIT_KEY, JSON.stringify({ since, seen }))
  } catch {
    // storage off: every visit is then a first visit
  }
}
