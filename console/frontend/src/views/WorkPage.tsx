/**
 * Work (`/work`): what is blocked, being built and waiting. Your verdicts sit on top; `pane=` picks the overview, the
 * board (with its own `view`, `sort`, `dir`), what finished today or what is next. `job=<name>&report=1` opens a report
 * over it.
 */
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { useBoard, useOffice, useToday } from '../api/queries'
import { OfflineLine } from '../components/page/OfflineLine'
import { Freshness, useReadingOld } from '../components/page/Freshness'
import { Problem } from '../components/page/Problem'
import { JobLink } from '../components/today/JobLink'
import { LoadingState } from '../components/ui/EmptyState'
import { Tabs } from '../components/ui/Tabs'
import { BlockedPanel } from '../components/work/BlockedPanel'
import { BuildingPanel } from '../components/work/BuildingPanel'
import { Details, FinishedList, NextList } from '../components/work/Lists'
import { PlanPanel } from '../components/work/PlanPanel'
import { OwnReviewPanel, ReviewPanel } from '../components/work/ReviewPanel'
import { VerdictList } from '../components/work/VerdictList'
import { boardGaps, boardUnread, decisionsRead, groupWork, type WorkGroups } from '../components/work/workModel'
import { useFirstReadError } from '../lib/keptError'
import { usePane } from '../lib/urlState'
import { useUi } from '../state/ui'
import { BoardView } from './BoardView'

const PANES = ['now', 'board', 'finished', 'next'] as const

interface Certainty {
  /** The jobs could not be read at all. */
  jobsUnread: boolean
  /** Your decisions were asked for and could not all be looked up. */
  decisionsUnsure: boolean
  /** Both sources were read in full just now, so "nothing" can be said. */
  whole: boolean
}

function Sentence({ work, sure, open, onWaiting }: { work: WorkGroups; sure: Certainty; open: boolean; onWaiting: () => void }) {
  const decisions = work.decisions.length
  const blocked = work.blocked.length
  const building = work.building.length
  const waiting = work.waiting.length
  const built = `${building} ${building === 1 ? 'job is' : 'jobs are'} being built.`
  const parts: string[] = []
  if (sure.jobsUnread) parts.push('Could not read the jobs.')
  else if (sure.decisionsUnsure) parts.push('Your decisions could not all be checked.')
  if (decisions) parts.push(`${decisions} ${decisions === 1 ? 'job needs' : 'jobs need'} your decision.`)
  if (!sure.jobsUnread) {
    if (blocked) parts.push(`${blocked} ${blocked === 1 ? 'job is' : 'jobs are'} blocked.`)
    else {
      if (sure.whole && building) parts.push('Nothing is blocked in what I can see.')
      if (building) parts.push(built)
      else if (sure.whole) parts.push('No job is being built in what I can see.')
    }
    if (!parts.length && !waiting) parts.push("I can't tell from this reading whether anything is blocked.")
  }
  return (
    <p data-testid="work-sentence" className="text-[17px] font-semibold text-fg">
      {parts.join(' ')}
      {!sure.jobsUnread && waiting > 0 && (
        <>
          {' '}
          <button type="button" aria-expanded={open} onClick={onWaiting} className="underline decoration-line-strong underline-offset-4 hover:decoration-accent">
            {waiting} {waiting === 1 ? 'is' : 'are'} waiting to be checked.
          </button>
        </>
      )}
      {!sure.jobsUnread && work.sentBack > 0 && ` ${work.sentBack} ${work.sentBack === 1 ? 'was' : 'were'} sent back.`}
    </p>
  )
}

function NowPane() {
  const board = useBoard()
  const office = useOffice()
  const { search } = useUi()
  const [checking, setChecking] = useState(false)
  const boardAge = useReadingOld(board.dataUpdatedAt, { paused: board.fetchStatus === 'paused' })
  const officeAge = useReadingOld(office.dataUpdatedAt, { paused: office.fetchStatus === 'paused' })
  const failed = useFirstReadError(board)
  const officeFailed = useFirstReadError(office)
  const data = board.data

  const unread = data ? boardUnread(data) : !!failed
  const work = groupWork(unread ? undefined : data, office.data)
  const gaps = data && !unread ? boardGaps(data) : []
  const decisionsUnsure = office.data ? office.isError || !decisionsRead(office.data) : !!officeFailed
  const sure: Certainty = {
    jobsUnread: unread,
    decisionsUnsure,
    whole: !!data && !board.isError && !boardAge.aged && gaps.length === 0 && !!office.data && !officeAge.aged && !decisionsUnsure,
  }
  // Nothing is said until both have answered or failed: half an answer can read as an all-clear.
  const answered = (!!data || !!failed) && (!!office.data || !!officeFailed)
  const retry = () => void board.refetch()

  return (
    <div className="size-full overflow-y-auto px-5 py-4">
      <div className="mx-auto max-w-[1100px] space-y-3">
        {answered && <Sentence work={work} sure={sure} open={checking} onWaiting={() => setChecking(!checking)} />}
        {data && !unread && (
          <Freshness at={data.generated_at} received={board.dataUpdatedAt} failed={board.isError} old={boardAge.old} what="the jobs" onRetry={retry} />
        )}
        {!data && !failed && (board.fetchStatus === 'paused' ? <OfflineLine /> : <LoadingState label="Reading the jobs…" />)}
        {unread && <Problem what="Could not read the jobs." error={failed || data?.error || boardGaps(data!).join('\n')} onRetry={retry} />}
        {gaps.length > 0 && (
          <div>
            <p className="text-[12.5px] text-attention">Some jobs could not be read, so this may be incomplete.</p>
            <Details lines={gaps} />
          </div>
        )}
        {search.trim() !== '' && (
          <Link to={`/work?${new URLSearchParams({ pane: 'board', q: search.trim() })}`} className="block text-[12.5px] text-accent-strong hover:underline">
            Search the board for “{search.trim()}”
          </Link>
        )}
        <div className="grid grid-cols-1 items-start gap-3 lg:grid-cols-2">
          <OwnReviewPanel reviews={work.own} />
          <BlockedPanel tasks={work.blocked} />
          <BuildingPanel tasks={work.building} />
          {checking && <ReviewPanel tasks={work.waiting} />}
          <PlanPanel />
        </div>
        <Link to="/work?pane=board" className="inline-block text-[12.5px] text-fg-3 hover:text-fg hover:underline">
          All jobs
        </Link>
      </div>
    </div>
  )
}

export function WorkPage() {
  const [pane, setPane] = usePane(PANES)
  const [params] = useSearchParams()
  const today = useToday()
  return (
    <section aria-label="Work view" className="flex size-full flex-col">
      <div className="flex items-center gap-3 border-b border-line px-5 py-1.5">
        <span className="text-[14px] font-semibold text-fg">Work</span>
        <Tabs
          size="sm"
          label="Work sections"
          value={pane}
          onChange={setPane}
          items={[
            { key: 'now', label: 'Now' },
            { key: 'board', label: 'Board' },
            // No zero: an empty list can be one that could not be read.
            { key: 'finished', label: 'Finished today', count: today.data?.finished_today.length || null },
            { key: 'next', label: 'Next up', count: today.data?.next_up.length || null },
          ]}
        />
      </div>
      <VerdictList />
      <div className="relative min-h-0 flex-1">
        {pane === 'now' && <NowPane />}
        {pane === 'board' && <BoardView />}
        {pane === 'finished' && <FinishedList />}
        {pane === 'next' && <NextList />}
      </div>
      {params.get('report') === '1' && <JobLink />}
    </section>
  )
}
