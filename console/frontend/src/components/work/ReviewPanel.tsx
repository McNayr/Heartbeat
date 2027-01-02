/**
 * ReviewPanel: the list behind "5 are waiting to be checked". ClosedPanel and UnsurePanel: the lists behind the
 * closed-without-a-verdict and the "can't tell" counts. OwnReviewPanel: jobs only you review that nobody escalated,
 * which the verdict list does not hold.
 */
import { useState } from 'react'
import type { BoardTask } from '../../api/types'
import { useUrlPatch } from '../../lib/urlState'
import { MORE, Panel } from '../today/Panel'
import { plainTitle } from '../today/plain'
import { JobPanel } from './JobPanel'
import { jobPhrase, type OwnReview } from './workModel'

const OWN_LIMIT = 3

export function ReviewPanel({ tasks }: { tasks: BoardTask[] }) {
  if (tasks.length === 0) return null
  return <JobPanel label="Waiting to be checked" title={`${tasks.length} ${tasks.length === 1 ? 'is' : 'are'} waiting to be checked`} tasks={tasks} />
}

/** The card's own phrase can say "waiting for review", which a closed job is not: only a failure's words are kept. */
const closedWords = (task: BoardTask): BoardTask => ({
  ...task,
  summary: (task.status === 'triage' && jobPhrase(task)) || 'Closed without a review verdict',
})

export function ClosedPanel({ tasks }: { tasks: BoardTask[] }) {
  if (tasks.length === 0) return null
  return <JobPanel label="Closed without a review" title={`${tasks.length} closed without a review verdict`} tasks={tasks.map(closedWords)} />
}

export function UnsurePanel({ tasks }: { tasks: BoardTask[] }) {
  if (tasks.length === 0) return null
  const unsaid = tasks.map((task) => ({ ...task, summary: 'Not known whether it still waits' }))
  return <JobPanel label="Not known" title={`${tasks.length} may or may not still wait`} tasks={unsaid} />
}

export function OwnReviewPanel({ reviews }: { reviews: OwnReview[] }) {
  const patch = useUrlPatch()
  const [all, setAll] = useState(false)
  if (reviews.length === 0) return null
  const hidden = all ? 0 : Math.max(0, reviews.length - OWN_LIMIT)
  return (
    <Panel label="Yours to review" title={`${reviews.length} ${reviews.length === 1 ? 'job is' : 'jobs are'} yours to review`}>
      <ul className="grid gap-1.5">
        {(all ? reviews : reviews.slice(0, OWN_LIMIT)).map((review) => (
          <li key={review.job} className="rounded-card border border-line bg-panel/70 px-2 py-1.5">
            <button type="button" onClick={() => patch({ job: review.job, report: '1' }, { replace: false })} className="text-left text-[13px] text-fg hover:underline">
              {plainTitle(review.task ?? '') ?? `Job for ${review.who}`}
            </button>
            <p className="text-[11.5px] text-fg-3">{review.who}</p>
          </li>
        ))}
      </ul>
      {hidden > 0 && (
        <button type="button" onClick={() => setAll(true)} className={`${MORE} self-start`}>
          and {hidden} more
        </button>
      )}
    </Panel>
  )
}
