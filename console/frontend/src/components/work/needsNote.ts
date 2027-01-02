/** What to say about the Office's `needs_you` when it was not read in full; null when it was. */
import type { Office } from '../../api/types'

export const UNCHECKED = 'Could not check what needs you.'

export function needsNote({ needs_you, unread }: Pick<Office, 'needs_you' | 'unread'>): string | null {
  if (!needs_you) return UNCHECKED
  if (!unread.length) return null
  // A damaged verdict record can also hide his own answer, so a listed job may be one he has closed.
  const answered = needs_you.length && unread.includes('ledger') ? ' A job listed here may already be answered.' : ''
  return `Some company records could not be read, so this list may be incomplete.${answered}`
}
