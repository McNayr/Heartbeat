/** GET /api/briefing (backend briefing.py). A section that is missing or misshapen reads as unread, never as empty. */
import { ApiError, apiBase, fetchRead, fixtureResponse, usingFixtures } from '../../api/client'

export interface BriefingItem {
  id: string
  text: string
  detail: string
  open: string
  record: string[]
}

export interface Section {
  items: BriefingItem[]
  /** The sources that were not read in full; [] with no items means nothing happened. */
  unread: string[]
}

export interface BriefingDoc {
  generated_at: number
  since: number
  needs_you: Section
  live: Section
  sent_back: Section
  /** Sent back, then accepted and merged. */
  made_it: Section
  decided: Section
}

type Raw = Record<string, unknown>
const obj = (v: unknown): Raw => (v && typeof v === 'object' && !Array.isArray(v) ? (v as Raw) : {})
const str = (v: unknown): string => (typeof v === 'string' ? v : '')
const strings = (v: unknown): string[] => (Array.isArray(v) ? v.map(str).filter(Boolean) : [])

function section(value: unknown, name: string): Section {
  const raw = obj(value)
  if (!Array.isArray(raw.items) || !Array.isArray(raw.unread)) return { items: [], unread: [name] }
  return {
    items: raw.items.map(obj).map((i) => ({
      id: str(i.id),
      text: str(i.text),
      detail: str(i.detail),
      open: str(i.open),
      record: strings(i.record),
    })),
    unread: strings(raw.unread),
  }
}

/** `since` in epoch seconds; null asks for the backend's first-visit window. */
export async function fetchBriefing(since: number | null): Promise<BriefingDoc> {
  const path = since == null ? '/api/briefing' : `/api/briefing?since=${since}`
  let status: number
  let body: unknown
  if (usingFixtures()) ({ status, body } = fixtureResponse('GET', path))
  else {
    const res = await fetchRead(apiBase() + path, { headers: { accept: 'application/json' } })
    status = res.status
    body = await res.json().catch(() => null)
  }
  const raw = obj(body)
  if (status >= 400 || typeof raw.generated_at !== 'number' || typeof raw.since !== 'number') {
    throw new ApiError(status, path, body)
  }
  return {
    generated_at: raw.generated_at,
    since: raw.since,
    needs_you: section(raw.needs_you, 'what needs you'),
    live: section(raw.live, 'what went live'),
    sent_back: section(raw.sent_back, 'what was sent back'),
    made_it: section(raw.made_it, 'what was sent back and then made it'),
    decided: section(raw.decided, 'what was decided'),
  }
}
