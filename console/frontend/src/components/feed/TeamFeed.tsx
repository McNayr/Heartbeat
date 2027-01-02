/**
 * The team feed: what the staff said and did, newest first, with a filter by person. A page mounts <TeamFeed />; it
 * needs only the router and the query client. "Reply" opens the ask drawer (the shell's), so the message goes to
 * Master Control and only when he presses Send.
 */
import { useState } from 'react'
import { Link } from 'react-router'
import { useFirstReadError } from '../../lib/keptError'
import { absoluteTime, relativeTime } from '../../lib/time'
import { Section } from '../chrome/Section'
import { initials, roomColour } from '../office/office'
import { Freshness, useReadingOld } from '../page/Freshness'
import { OfflineLine } from '../page/OfflineLine'
import { LoadingState } from '../ui/EmptyState'
import { NoAnswerLine } from '../ui/NoAnswer'
import { useFeed, type FeedPage, type FeedPerson, type FeedPost } from './api'
import { replyTo } from './reply'

/**
 * When each first page was received, and whether a refresh of it has failed since. Loading older posts keeps the first
 * page but resets the query's own error and time, so neither is taken from the query alone.
 */
const firstPages = new WeakMap<FeedPage, { received: number; failed: boolean }>()

function firstPage(page: FeedPage, updatedAt: number, failedNow: boolean) {
  const seen = firstPages.get(page) ?? { received: updatedAt, failed: false }
  const next = { received: seen.received, failed: seen.failed || failedNow }
  firstPages.set(page, next)
  return next
}

const SOURCES: Record<string, string> = {
  roster: 'the team list',
  reports: 'job reports',
  reviews: 'reviews',
  merges: 'merges',
  questions: 'questions',
}

const BUTTON = 'rounded-md border border-line px-2.5 py-1 text-[12px] text-fg-2 hover:text-fg disabled:opacity-60'

function Avatar({ person }: { person: FeedPerson | null }) {
  return (
    <span
      aria-hidden
      data-testid="feed-avatar"
      className="grid size-8 shrink-0 place-items-center rounded-full border-2 text-[11px] font-semibold text-fg"
      style={{ borderColor: person?.room ? roomColour(person.room) : 'var(--color-line)' }}
    >
      {person ? initials(person.name) : '?'}
    </span>
  )
}

function Post({ post }: { post: FeedPost }) {
  const iso = post.at == null ? null : new Date(post.at * 1000).toISOString()
  const who = post.person?.name ?? 'n/a'
  return (
    <li>
      <article aria-label={`${who}: ${post.text}`} className="flex gap-3 border-t border-line px-4 py-3">
        <Avatar person={post.person} />
        <div className="flex min-w-0 flex-col gap-1">
          <p className="flex flex-wrap items-baseline gap-x-2">
            <span className="text-[12.5px] font-semibold text-fg">{who}</span>
            {iso ? (
              <time dateTime={iso} title={absoluteTime(iso)} className="text-[11px] text-fg-3">
                {relativeTime(iso)}
              </time>
            ) : (
              <span className="text-[11px] text-fg-3">time n/a</span>
            )}
          </p>
          <p className="break-words text-[12.5px] text-fg-2">
            {post.text}
            {post.title && <span className="text-fg-3"> · {post.title}</span>}
            {post.project && <span className="text-fg-3"> · {post.project}</span>}
          </p>
          {post.quote && <blockquote className="break-words border-l-2 border-line pl-2 text-[13px] text-fg">{post.quote}</blockquote>}
          {post.want && <p className="break-words text-[12.5px] text-fg-2">Asks: {post.want}</p>}
          {post.record.open && (
            <Link to={post.record.open} className="self-start text-[12px] text-accent hover:underline">
              {post.record.open.startsWith('/vault') ? 'Open note' : 'Open report'}
            </Link>
          )}
          <button type="button" onClick={() => replyTo(post)} aria-label={post.person ? `Reply to ${who}` : 'Reply to this post'} className="self-start text-[12px] text-accent hover:underline">
            Reply
          </button>
          {post.record.details && (
            <details className="text-[11px] text-fg-3">
              <summary className="cursor-pointer">Details</summary>
              <code className="break-all">{post.record.details}</code>
            </details>
          )}
        </div>
      </article>
    </li>
  )
}

/** The lines for a feed never read. Key it by person, so one person's kept error is not shown under another. */
function FirstRead({ feed, retryLabel }: { feed: ReturnType<typeof useFeed>; retryLabel: string }) {
  const failed = useFirstReadError(feed)
  if (!failed) {
    if (!feed.isPending) return null
    return feed.fetchStatus === 'paused' ? <OfflineLine className="px-4 pb-3" /> : <LoadingState label="Loading the feed…" className="px-4 pb-3" />
  }
  return (
    <div role="alert" className="flex flex-col items-start gap-2 px-4 pb-3 text-[12.5px] text-fg-2">
      <p>Could not read the team feed.</p>
      <NoAnswerLine error={failed} />
      <button type="button" className={BUTTON} onClick={() => void feed.refetch()}>
        {retryLabel}
      </button>
      <details className="text-[11px] text-fg-3">
        <summary className="cursor-pointer">Details</summary>
        <code className="break-all">{failed instanceof Error ? failed.message : failed}</code>
      </details>
    </div>
  )
}

/** `retryLabel` lets a page with more than one retry button say which is which. */
export function TeamFeed({ className, retryLabel = 'Try again' }: { className?: string; retryLabel?: string }) {
  const [person, setPerson] = useState<FeedPerson | null>(null)
  const feed = useFeed(person?.slug ?? '')
  const pages = feed.data?.pages ?? []
  const first = pages[0]
  const posts = pages.flatMap((p) => p.posts)
  const unread = [...new Set(pages.flatMap((p) => p.unread))]
  const listed = first?.people ?? []
  // the chosen person stays in the list while their page loads
  const people = person && !listed.some((p) => p.slug === person.slug) ? [person, ...listed] : listed
  // a failure to load older posts is said beside their button, and leaves the newest ones current
  // while a request runs or waits for the network, the query still holds the last error but no longer says it was the
  // older posts'
  const failedNow = feed.isRefetchError && !feed.isFetchNextPageError && feed.fetchStatus === 'idle'
  const head = first ? firstPage(first, feed.dataUpdatedAt, failedNow) : null
  const failed = head?.failed ?? failedNow
  const age = useReadingOld(head?.received, { paused: feed.fetchStatus === 'paused' })

  const filter = (
    <label className="flex items-center gap-1.5 text-[11.5px] text-fg-3">
      Person
      <select
        value={person?.slug ?? ''}
        onChange={(e) => setPerson(people.find((p) => p.slug === e.target.value) ?? null)}
        className="rounded-md border border-line bg-transparent px-1.5 py-0.5 text-[12px] text-fg"
      >
        <option value="">Everyone</option>
        {people.map((p) => (
          <option key={p.slug} value={p.slug}>
            {p.name}
          </option>
        ))}
      </select>
    </label>
  )

  return (
    <Section title="Team feed" right={filter} className={className}>
      {first && (
        <div className="px-4 pb-2">
          <Freshness at={new Date(first.generated_at * 1000).toISOString()} received={head?.received} failed={failed} paused={feed.fetchStatus === 'paused'} old={age.old} />
        </div>
      )}
      {unread.length > 0 && (
        <p role="alert" className="px-4 pb-2 text-[12px] text-unranked">
          Could not read all of {unread.map((s) => SOURCES[s] ?? s).join(', ')}. Posts may be missing.
        </p>
      )}
      <FirstRead key={person?.slug ?? ''} feed={feed} retryLabel={retryLabel} />
      {first && posts.length === 0 && unread.length === 0 && (
        <p className="px-4 pb-3 text-[12.5px] text-fg-3">{failed || age.old ? 'Posts unknown.' : person ? `No posts from ${person.name}.` : 'No posts yet.'}</p>
      )}
      {posts.length > 0 && (
        <ul>
          {posts.map((post) => (
            <Post key={post.id} post={post} />
          ))}
        </ul>
      )}
      {feed.hasNextPage && (
        <div className="flex items-center gap-2 border-t border-line px-4 py-2.5">
          <button type="button" className={BUTTON} disabled={feed.isFetchingNextPage} onClick={() => void feed.fetchNextPage()}>
            Show older posts
          </button>
          {feed.isFetchNextPageError && (
            <span role="alert" className="text-[12px] text-unranked">
              Could not load older posts.
            </span>
          )}
        </div>
      )}
    </Section>
  )
}
