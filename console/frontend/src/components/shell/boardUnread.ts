/** What of the cards could not be read. A count over `tasks` is not the whole count while this says so. */
import type { BoardResponse, BoardTask } from '../../api/types'

/** The server's entry for a boards folder it cannot list: which named boards are in it is unknown. */
export const NAMED_BOARDS = 'named-boards'

/** The portfolio is polled less often than the rest, so its reading turns old later. */
export const PORTFOLIO_OLD_MS = 5 * 60_000

export const BLOCKED_UNKNOWN = 'blocked cards unknown: a card board could not be read'

/** The label of a project whose known blocked cards are only a minimum. */
export const blockedAtLeast = (known: number) => `at least ${known} blocked; a card board could not be read`

/** The boards the server could not read. A readable entry has no `tasks` key, so only null counts. */
export const unreadBoards = (data: BoardResponse | undefined) => data?.boards?.filter((b) => b.tasks === null) ?? []

/** True when the cards could not be fetched and there is no earlier reading to show. It stays true while a failed
 *  first fetch is tried again: that puts the query back to pending, but keeps `errorUpdateCount`. */
export const cardsUnfetched = (read: { data: unknown; isError: boolean; errorUpdateCount: number }) =>
  !read.data && (read.isError || read.errorUpdateCount > 0)

/** Whether every project's count of blocked cards is unknown: any board can hold any project's card, and a reading that
 *  is `old` or could not be refreshed does not say what is blocked now. */
export const projectCardsUnknown = (read: { data: BoardResponse | undefined; isError: boolean; errorUpdateCount: number }, old = false) =>
  old || read.isError || cardsUnfetched(read) || unreadBoards(read.data).length > 0

/** slug -> blocked cards of that project, on whatever board they sit. Staff jobs are not counted here. */
export function blockedByProject(tasks: BoardTask[]): Map<string, number> {
  const counts = new Map<string, number>()
  for (const t of tasks) {
    if (t.status !== 'blocked' || t.source === 'dispatch') continue
    // An older backend sends no project_slug; there the board's slug is all there is.
    const slug = t.project_slug === undefined ? t.board : t.project_slug
    if (slug) counts.set(slug, (counts.get(slug) ?? 0) + 1)
  }
  return counts
}
