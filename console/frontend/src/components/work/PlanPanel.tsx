/** "24 of 35 pieces are done": Today's progress bars, with when they were read and the way to what is next. */
import { KEEP_READING } from '../../api/queries'
import { Link } from 'react-router'
import { useProgress } from '../../api/progress'
import { useFirstReadError } from '../../lib/keptError'
import { Freshness, useReadingOld } from '../page/Freshness'
import { Problem } from '../page/Problem'
import { MORE } from '../today/Panel'
import { ProgressPanel } from '../today/Progress'
import { isoOf } from '../today/time'

export function PlanPanel() {
  const progress = useProgress()
  const { old } = useReadingOld(progress.dataUpdatedAt, { paused: progress.fetchStatus === 'paused' })
  const failed = useFirstReadError(progress)
  if (!progress.data && failed) return <Problem what="Could not read progress." error={failed} onRetry={() => progress.refetch(KEEP_READING)} />
  return (
    <div className="flex min-w-0 flex-col gap-1">
      {progress.data && (
        <Freshness at={isoOf(progress.data.generated_at)} failed={progress.isError} old={old} what="progress" quiet />
      )}
      <ProgressPanel />
      <Link to="/work?pane=next" className={`${MORE} self-start`}>
        See what is next
      </Link>
    </div>
  )
}
