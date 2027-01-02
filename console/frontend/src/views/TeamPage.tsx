/**
 * Team (`/team`): who is doing what. `pane=` picks the office floor, the sessions, the tool calls or the history;
 * each keeps its own params. `job=<name>` opens a person's card (with `report=1`, the job's report).
 */
import { useToday } from '../api/queries'
import { AgentSwimlanes } from '../components/activity/swimlanes/AgentSwimlanes'
import { TeamFeed } from '../components/feed/TeamFeed'
import { SystemChecks } from '../components/health/SystemChecks'
import { Freshness } from '../components/page/Freshness'
import { OfflineLine } from '../components/page/OfflineLine'
import { Problem } from '../components/page/Problem'
import { Checks } from '../components/team/Checks'
import { JobLink } from '../components/today/JobLink'
import { isoOf } from '../components/today/time'
import { LoadingState } from '../components/ui/EmptyState'
import { Tabs } from '../components/ui/Tabs'
import { useFirstReadError } from '../lib/keptError'
import { usePane } from '../lib/urlState'
import { AgentsView } from './AgentsView'
import { OfficeView } from './OfficeView'

const PANES = ['office', 'sessions', 'tools', 'history'] as const

function History() {
  const today = useToday()
  const data = today.data
  const failed = useFirstReadError(today)
  return (
    <div className="size-full overflow-y-auto px-5 py-4">
      <div className="mx-auto max-w-[820px] space-y-3">
        {/* What may need a response comes first; the feed grows, so it comes last. */}
        <SystemChecks retryLabel="Try reading the checks again" />
        {failed && <Problem what="Could not read the check-ins and tests." error={failed} onRetry={() => void today.refetch()} />}
        {!data && !failed && (today.fetchStatus === 'paused' ? <OfflineLine /> : <LoadingState label="Reading…" />)}
        {data && (
          <>
            <Checks health={data.health} />
            <Freshness
              at={isoOf(data.generated_at)}
              failed={today.isError}
              what="the check-ins and tests"
              nameWhenOld
              received={today.dataUpdatedAt}
              paused={today.fetchStatus === 'paused'}
              arriving
            />
          </>
        )}
        <TeamFeed retryLabel="Try reading the feed again" />
      </div>
    </div>
  )
}

export function TeamPage() {
  const [pane, setPane] = usePane(PANES)
  return (
    <section aria-label="Team view" className="flex size-full flex-col">
      <div className="flex items-center gap-3 border-b border-line px-5 py-1.5">
        <span className="text-[14px] font-semibold text-fg">Team</span>
        <Tabs
          size="sm"
          label="Team sections"
          value={pane}
          onChange={setPane}
          items={[
            { key: 'office', label: 'Office floor' },
            { key: 'sessions', label: 'Sessions' },
            { key: 'tools', label: 'Tool calls' },
            { key: 'history', label: 'History' },
          ]}
        />
      </div>
      <div className="relative min-h-0 flex-1">
        {pane === 'office' && <OfficeView />}
        {pane === 'sessions' && <AgentsView />}
        {pane === 'tools' && <AgentSwimlanes modes={null} />}
        {pane === 'history' && <History />}
      </div>
      <JobLink />
    </section>
  )
}
