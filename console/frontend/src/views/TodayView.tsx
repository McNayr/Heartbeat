/** Today, the home page: one sentence, what needs you, what happened since the last visit, the message box, then three small charts. */
import { Link } from 'react-router'
import { useOverview } from '../api/overview'
import { useProgress } from '../api/progress'
import { useToday } from '../api/queries'
import { Briefing } from '../components/briefing/Briefing'
import { Freshness, oldestReading, useReadingOld } from '../components/page/Freshness'
import { Footer, troubles } from '../components/today/Footer'
import { GoalsPanel } from '../components/today/Goals'
import { NeedsYou, QuestionsLine } from '../components/today/NeedsYou'
import { ProgressPanel, progressRead } from '../components/today/Progress'
import { RambleBox } from '../components/today/RambleBox'
import { headline } from '../components/today/sentence'
import { isoOf } from '../components/today/time'
import { WorkChart } from '../components/today/WorkChart'
import { WorkingNow, workers } from '../components/today/WorkingNow'

export function TodayView() {
  const today = useToday()
  const overview = useOverview()
  const progress = useProgress()
  const data = today.data
  const extra = overview.data
  // first answer only: asking again after a failure resets isError, which would blink the page
  const reading = (!data && !today.isFetched) || (!extra && !overview.isFetched)
  // questions can wait: only approvals and escalations are "needs you". A failed check still shows what it found.
  const found = data ? (data.needs_you ?? data.needs_you_partial).filter((n) => n.kind !== 'question') : null
  const onlyQuestionsFailed = !!data && data.needs_you_unread.length > 0 && data.needs_you_unread.every((s) => s === 'questions')
  const incomplete = !!data && data.needs_you == null && !onlyQuestionsFailed
  const needs = found?.length ?? null
  const working = data?.working_now ? workers(data.working_now).filter((w) => w.state === 'working').length : null
  // one stamp for the page, from the readings on screen. A source never read is named by its own panel.
  const shown = (
    [
      ['what needs you', today],
      ["today's work", overview],
      ['progress', progress],
    ] as const
  ).flatMap(([name, q]) =>
    q.data ? [{ name, at: isoOf(q.data.generated_at), received: q.dataUpdatedAt, failed: q.isError, paused: q.fetchStatus === 'paused' }] : [],
  )
  const stamp = oldestReading(shown)
  const { old, aged } = useReadingOld(stamp.received, { paused: shown.some((s) => s.paused), arriving: true })
  const warned = stamp.failed || old
  const freshness = <Freshness at={stamp.at} failed={stamp.failed} what={stamp.what} old={old} />
  // the all-clear waits for progress; anything that needs him is said at once
  const waiting = needs === 0 && !incomplete && !progress.data && !progress.isFetched
  const sentence =
    reading || waiting
      ? 'Reading today…'
      : headline({
          needs,
          incomplete,
          working,
          questions: extra?.questions?.count ?? null,
          // the report says what went live, so `fresh` is only passed to say it could not be read
          fresh: extra?.new_today == null ? null : undefined,
          // the two requests can disagree for one refresh: either one failing to read the questions counts
          rest: !data?.needs_you_unread.includes('questions') && extra?.questions != null && extra.new_today != null && extra.finished_total != null && extra.work_by_hour != null && !progress.isError && progressRead(progress.data),
          healthy: data ? troubles(data).length === 0 : false,
          // the warning waits for a refetch to land; an all-clear does not
          stale: stamp.failed || aged,
        })
  return (
    <section aria-label="Today view" className="size-full overflow-y-auto">
      <div className="mx-auto flex max-w-[1200px] flex-col gap-3 px-5 py-3">
        <h1 className="sr-only">Today</h1>
        <p role="status" data-testid="headline" className="text-[22px] font-semibold tracking-[-0.01em] text-fg">
          {sentence}
        </p>
        {warned && freshness}
        {found && <NeedsYou items={found} />}
        {!reading && <QuestionsLine questions={extra?.questions ?? null} />}
        <Briefing onToday />
        <RambleBox />
        <div className="grid items-start gap-3 lg:grid-cols-3">
          <ProgressPanel />
          {!reading && (
            <>
              <WorkingNow items={data?.working_now ?? null} counted={!needs && working != null} />
              <WorkChart overview={extra} />
            </>
          )}
        </div>
        <GoalsPanel />
        {!reading && <Footer data={data} />}
        {!reading && !warned && freshness}
        <Link to="/help" className="self-end rounded-md border border-line px-2.5 py-1 text-[12px] text-fg-2 hover:border-accent/50 hover:text-fg">
          Computer help
        </Link>
      </div>
    </section>
  )
}
