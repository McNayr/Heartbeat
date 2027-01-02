/**
 * ReviewPanel: the list behind "5 are waiting to be checked". OwnReviewPanel: jobs only you review that nobody
 * escalated, which the verdict list does not hold.
 */
import { useState } from 'react'
import type { BoardTask } from '../../api/types'
import { useUrlPatch } from '../../lib/urlState'
import { MORE, Panel } from '../today/Panel'
import { plainTitle } from '../today/plain'
import { JobPanel } from './JobPanel'
import type { OwnReview } from './workModel'

const OWN_LIMIT = 3

export function ReviewPanel({ tasks }: { tasks: BoardTask[] }) {
  if (tasks.length === 0) return null
  return <JobPanel label="Waiting to be checked" title={`${tasks.length} ${tasks.length === 1 ? 'is' : 'are'} waiting to be checked`} tasks={tasks} />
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
