/** "Reply" on a team feed post: the ask drawer, about that post, with its text quoted. Nothing is sent from here. */
import { absoluteTime } from '../../lib/time'
import { NAME_MAX, NO_NAME, openAsk, quoteLine } from '../ask/askStore'
import type { FeedPost } from './api'

export function replyTo(post: FeedPost): void {
  const name = post.person ? quoteLine(post.person.name, NAME_MAX) : NO_NAME
  const when = post.at == null ? 'time n/a' : absoluteTime(new Date(post.at * 1000).toISOString())
  const lines = [
    [post.text, post.title, post.project].filter(Boolean).join(' · '),
    post.quote ? `Quote: ${post.quote}` : '',
    post.want ? `Asks: ${post.want}` : '',
  ]
  const title = post.person ? `Post by ${name}, ${when}` : `An unnamed post, ${when}`
  openAsk({ about: { title, link: post.record.open ?? undefined, quote: { id: post.id, from: name, lines } } })
}
