/** The facts of one run, for the rows the Console has no other record view for. */
import { Link } from 'react-router'
import { useBoard } from '../../api/queries'
import { absoluteTime, relativeTime } from '../../lib/time'
import { NAMED_BOARDS, cardsUnfetched, unreadBoards } from '../shell/boardUnread'
import { KeyValue, Section, SidePanel, type KeyValueRow } from '../ui/SidePanel'
import { SOURCE_LABEL, type Run } from './runsModel'

const when = (iso: string | null, now: number) => (iso ? `${absoluteTime(iso)} · ${relativeTime(iso, now)}` : 'n/a')

function why(run: Run): string {
  if (run.drilldown.kind === 'watch') return 'The Console cannot show a worker profile’s transcript yet. The session id above names it.'
  if (run.drilldown.kind === 'board') return 'No worker session was found for this card, so there is no transcript to open.'
  return 'This run’s session is not one the Console can open.'
}

export function RunRecord({ run, who, now, onClose }: { run: Run; who: string; now: number; onClose: () => void }) {
  const board = useBoard()
  const cardId = run.source === 'kanban' ? (run.id.split(':').at(-1) ?? null) : null
  const card = cardId ? board.data?.tasks.find((t) => t.id === cardId) : undefined
  // A card that is not in `tasks` may only be missing because its board could not be read. A run id is
  // `kanban:<board>:<task id>`, so no other board is to blame.
  const slug = run.id.split(':')[1]
  const unread = unreadBoards(board.data).filter((b) => b.slug === slug || b.slug === NAMED_BOARDS)
  const lost = card
    ? null
    : cardsUnfetched(board)
      ? 'The cards could not be read, so this card is unknown.'
      : unread.length
        ? `The card may be on a board that could not be read: ${unread.map((b) => (b.reason ? `${b.name} (${b.reason})` : b.name)).join(', ')}.`
        : null

  const rows: KeyValueRow[] = [
    ['Source', SOURCE_LABEL[run.source]],
    ['Who', who],
    ['State', run.state],
    ['Started', when(run.since, now)],
    [run.activity_tracked === false ? 'Last recorded change' : 'Last activity', when(run.last_activity_at, now)],
    ['Terminal', run.terminal ?? 'n/a', { mono: true }],
    ['Run id', run.id, { mono: true }],
  ]
  if (run.drilldown.kind === 'watch' || run.drilldown.kind === 'activity') rows.push(['Session', run.drilldown.target || 'n/a', { mono: true }])
  if (cardId) rows.push(['Card', cardId, { mono: true }], ['Card status', card?.status ?? (lost ? 'unknown' : 'n/a')])

  return (
    <SidePanel open onClose={onClose} testId="run-record" title={run.what || run.id} subtitle={`${SOURCE_LABEL[run.source]} · ${who}`}>
      <div className="divide-y divide-line">
        <Section title="Facts">
          <KeyValue rows={rows} />
        </Section>
        {cardId && (
          <Section title="Card summary">
            <p className="text-[12.5px] text-fg-2">{lost ?? card?.summary ?? 'n/a'}</p>
            <Link to="/board" className="mt-2 inline-block text-[12.5px] text-accent-strong hover:underline">
              Open the Board
            </Link>
          </Section>
        )}
        <p className="px-4 py-3 text-[12px] text-fg-3">{why(run)}</p>
      </div>
    </SidePanel>
  )
}
