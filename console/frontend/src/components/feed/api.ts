/** GET /api/feed (backend feed.py): the team feed, newest first, a page at a time. Read-only. */
import { useInfiniteQuery } from '@tanstack/react-query'
import { ApiError, apiBase, fetchRead, usingFixtures } from '../../api/client'

export interface FeedPerson {
  slug: string
  name: string
  title: string | null
  room: string | null
}

export interface FeedPost {
  id: string
  type: 'report' | 'question' | 'review' | 'sent_back' | 'merge'
  /** Epoch seconds; null when the record does not say. */
  at: number | null
  /** Null when the record does not name who. */
  person: FeedPerson | null
  /** A plain statement of the event. */
  text: string
  /** The staff member's or the record's own words. */
  quote: string | null
  want: string | null
  title: string | null
  project: string | null
  record: { open: string | null; details: string | null }
}

export interface FeedPage {
  generated_at: number
  posts: FeedPost[]
  next_before: string | null
  people: FeedPerson[]
  /** The sources that were not read in full. */
  unread: string[]
}

const POLL_MS = 30_000

/** Fixture mode (the demo) has no feed, so it is empty. */
const noPosts = (): FeedPage => ({ generated_at: Math.floor(Date.now() / 1000), posts: [], next_before: null, people: [], unread: [] })

async function get(person: string, before: string): Promise<FeedPage> {
  if (usingFixtures()) return noPosts()
  const query = new URLSearchParams()
  if (person) query.set('person', person)
  if (before) query.set('before', before)
  const path = `/api/feed${query.size ? `?${query}` : ''}`
  const res = await fetchRead(apiBase() + path, { headers: { accept: 'application/json' } })
  const body: unknown = await res.json().catch(() => null)
  if (!res.ok || !body || !Array.isArray((body as FeedPage).posts)) throw new ApiError(res.status, path, body)
  return body as FeedPage
}

/** `person` is a slug, or '' for everybody. */
export const useFeed = (person: string) =>
  useInfiniteQuery({
    queryKey: ['feed', person],
    queryFn: ({ pageParam }) => get(person, pageParam),
    initialPageParam: '',
    getNextPageParam: (last) => last.next_before ?? undefined,
    refetchInterval: POLL_MS,
    retry: 1,
  })
