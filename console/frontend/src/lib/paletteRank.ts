/**
 * Ranking for the Ctrl/⌘K palette: how well a row matches the words, plus how often and how lately it was opened
 * (kept in this browser's localStorage).
 */
export interface Rankable {
  id: string
  label: string
  detail: string
  keywords: string
}

export interface Use {
  n: number
  at: number
}

export type Usage = Record<string, Use>

export const USAGE_KEY = 'hb.palette.usage'
const KEEP = 200
const DAY = 86_400_000

const fold = (s: string) => s.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()
const words = (s: string) => s.split(/[^\p{L}\p{N}]+/u).filter(Boolean)

/** Letters in order, starting at the start of a word. */
function fuzzy(label: string, needle: string): boolean {
  if (needle.length < 3) return false
  return words(label).some((word) => {
    if (word[0] !== needle[0]) return false
    let from = label.indexOf(word)
    for (const ch of needle) {
      const at = label.indexOf(ch, from)
      if (at < 0) return false
      from = at + 1
    }
    return true
  })
}

// The gaps between these are wider than the largest habit boost (140), so habit orders equal matches only.
function tokenScore(label: string, rest: string, needle: string): number | null {
  if (label === needle) return 1000
  if (label.startsWith(needle)) return 800
  if (words(label).some((w) => w.startsWith(needle))) return 600
  if (label.includes(needle)) return 400
  if (rest.includes(needle)) return 240
  return fuzzy(label, needle) ? 50 : null
}

/** null = no match. The whole phrase in the label wins; else every word has to match somewhere (the weakest counts). */
export function matchScore(item: Rankable, query: string): number | null {
  const needle = fold(query.trim())
  if (!needle) return 0
  const label = fold(item.label)
  const rest = fold(`${item.detail} ${item.keywords}`)
  const whole = tokenScore(label, rest, needle)
  const tokens = needle.split(/\s+/)
  if (tokens.length === 1) return whole
  const each = tokens.map((t) => tokenScore(label, rest, t))
  const split = each.every((s): s is number => s !== null) ? Math.min(...each) : null
  if (whole === null) return split
  return split === null ? whole : Math.max(whole, split)
}

function habit(use: Use | undefined, now: number): number {
  if (!use) return 0
  const age = now - use.at
  const recency = age < DAY ? 1 : age < 7 * DAY ? 0.7 : age < 30 * DAY ? 0.4 : 0.2
  return Math.min(140, 50 * Math.log2(1 + use.n) * recency)
}

/** The matching rows, best first; equal scores keep the order they came in. */
export function rank<T extends Rankable>(items: readonly T[], query: string, usage: Usage, now = Date.now()): T[] {
  const scored: { item: T; score: number }[] = []
  for (const item of items) {
    const match = matchScore(item, query)
    if (match !== null) scored.push({ item, score: match + habit(usage[item.id], now) })
  }
  return scored.sort((a, b) => b.score - a.score).map((s) => s.item)
}

export function loadUsage(): Usage {
  try {
    const raw: unknown = JSON.parse(localStorage.getItem(USAGE_KEY) ?? '{}')
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return {}
    const usage: Usage = {}
    for (const [id, value] of Object.entries(raw)) {
      const use = value as Partial<Use> | null
      if (use && typeof use.n === 'number' && typeof use.at === 'number') usage[id] = { n: use.n, at: use.at }
    }
    return usage
  } catch {
    return {}
  }
}

export function recordUse(id: string, now = Date.now()): void {
  const usage = loadUsage()
  usage[id] = { n: (usage[id]?.n ?? 0) + 1, at: now }
  const kept = Object.entries(usage)
    .sort(([, a], [, b]) => b.at - a.at)
    .slice(0, KEEP)
  try {
    localStorage.setItem(USAGE_KEY, JSON.stringify(Object.fromEntries(kept)))
  } catch {
    // Storage blocked or full: the palette still works, it just does not remember.
  }
}
