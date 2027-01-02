/**
 * Team (`/team`): who is doing what. The first section answers it: who waits on him, what is running, what ended.
 * `pane=` picks that, the office floor, the sessions, the tool calls, the history or the alert trial; each keeps its own
 * params. An address that names a person or an office tab without a `pane` is the office floor's. `job=<name>` opens a person's
 * card (with `report=1`, the job's report).
 */
import { useSearchParams } from 'react-router'
import { KEEP_READING, useAgents, useOffice, useToday } from '../api/queries'
import { AgentSwimlanes } from '../components/activity/swimlanes/AgentSwimlanes'
import { TeamFeed } from '../components/feed/TeamFeed'
import { Handoffs } from '../components/handoffs/Handoffs'
import { SystemChecks } from '../components/health/SystemChecks'
import { StartCompanyForm } from '../components/office/CompanyName'
import { Freshness, oldestReading, useReadingOld } from '../components/page/Freshness'
import { OfflineLine } from '../components/page/OfflineLine'
import { Problem } from '../components/page/Problem'
import { DayReplay } from '../components/replay/DayReplay'
import { useRuns } from '../components/runs/useRuns'
import { Checks } from '../components/team/Checks'
import { EndedPanel } from '../components/team/EndedPanel'
import { RunningPanel } from '../components/team/RunningPanel'
import { endedRuns, lostEnd, partlyUnread, runningRuns, teamSentence, waitingItems, type Unread } from '../components/team/teamModel'
import { WaitingPanel } from '../components/team/WaitingPanel'
import { JobLink } from '../components/today/JobLink'
import { isoOf } from '../components/today/time'
import { LoadingState } from '../components/ui/EmptyState'
import { Tabs } from '../components/ui/Tabs'
import { WakeBudget } from '../components/wake/WakeBudget'
import { useFirstReadError } from '../lib/keptError'
import { parseTs } from '../lib/time'
import { usePane } from '../lib/urlState'
import { AgentsView } from './AgentsView'
import { OfficeView } from './OfficeView'

type Pane = 'now' | 'office' | 'sessions' | 'tools' | 'history' | 'alerts'
const PANES: readonly [Pane, ...Pane[]] = ['now', 'office', 'sessions', 'tools', 'history', 'alerts']
/** The same sections for an address of the office floor that names no pane. */
const OFFICE_FIRST: readonly [Pane, ...Pane[]] = ['office', 'now', 'sessions', 'tools', 'history', 'alerts']
const OFFICE_PARAMS = ['staff', 'approval', 'seat', 'tab']

function Now() {
  const office = useOffice()
  const agents = useAgents()
  const runs = useRuns()
  const officeFailed = useFirstReadError(office)
  const agentsFailed = useFirstReadError(agents)
  const runsFailed = useFirstReadError(runs)
  const officeAge = useReadingOld(office.dataUpdatedAt, { paused: office.fetchStatus === 'paused' })
  const agentsAge = useReadingOld(agents.dataUpdatedAt, { paused: agents.fetchStatus === 'paused' })
  const runsAge = useReadingOld(runs.dataUpdatedAt, { paused: runs.fetchStatus === 'paused' })

  const sources = [
    { what: 'the team', query: office, failed: officeFailed, old: officeAge.aged },
    { what: 'the terminals', query: agents, failed: agentsFailed, old: agentsAge.aged },
    { what: 'the jobs', query: runs, failed: runsFailed, old: runsAge.aged },
  ]
  const retry = () => Promise.allSettled(sources.map((s) => s.query.refetch(KEEP_READING)))
  const pending = sources.some((s) => !s.query.data && !s.failed)
  // The error itself, so that "nothing answered" is still told apart from a refusal.
  const failed: Unread[] = sources.flatMap((s) => (!s.query.data && s.failed ? [{ what: s.what, error: s.failed }] : []))
  const partly = partlyUnread(office.data, runs.data, agents.data?.herdr).filter((u) => !failed.some((f) => f.what === u.what))
  const stale = sources.filter((s) => s.query.data && (s.query.isError || s.old)).map((s) => s.what)
  const unread = [...new Set([...failed.map((u) => u.what), ...partly.map((u) => u.what), ...stale])]
  const complete = !pending && unread.length === 0

  // Answers and "Show in Herdr" are off on the strength of a reading that could not be refreshed.
  const disabled = agents.isError || agents.fetchStatus === 'paused'
  const terminals = agents.data?.herdr.available ? agents.data.herdr.agents : []
  const allRuns = runs.data?.runs ?? []
  // The server's clock, so ages match the snapshot they came from.
  const now = parseTs(runs.data?.generated_at) ?? Date.now()
  const hours = office.data?.rules.done_hours ?? 12
  const waiting = waitingItems(office.data, terminals, allRuns)
  const running = runningRuns(allRuns)
  const reading = oldestReading(
    sources.flatMap((s) => (s.query.data ? [{ name: s.what, at: s.query.data.generated_at, received: s.query.dataUpdatedAt, failed: s.query.isError }] : [])),
  )

  return (
    <div className="size-full overflow-y-auto px-5 py-4">
      <div className="mx-auto max-w-[820px] space-y-3">
        {pending ? (
          sources.some((s) => s.query.fetchStatus === 'paused') ? (
            <OfflineLine />
          ) : (
            <LoadingState label="Reading the team…" />
          )
        ) : (
          <p data-testid="team-sentence" className="text-[15px] font-semibold text-fg">
            {teamSentence({
              waiting,
              running,
              unknown: allRuns.filter((r) => r.state === 'unknown').length,
              lost: allRuns.filter(lostEnd).length,
              decisions: office.data?.needs_you?.length ?? 0,
              unread,
              now,
            })}
          </p>
        )}
        <Freshness at={reading.at} received={reading.received} failed={reading.failed} what={reading.what} onRetry={retry} />
        {[...failed, ...partly].map((u) => (
          <Problem key={u.what} what={`Could not read ${u.what}.`} error={u.error} onRetry={retry} />
        ))}
        {office.data && !office.data.configured && office.data.can_start !== false && (
          <fieldset disabled={office.isError}>
            <StartCompanyForm />
          </fieldset>
        )}
        <WaitingPanel items={waiting} terminals={terminals} disabled={disabled} />
        {runs.data && (
          <>
            <RunningPanel runs={running} office={office.data} now={now} complete={complete} disabled={runs.isError} />
            <EndedPanel runs={endedRuns(allRuns, now, hours)} office={office.data} hours={hours} complete={complete} blocked={waiting.some((w) => w.blocked)} disabled={runs.isError} />
          </>
        )}
      </div>
    </div>
  )
}

function History() {
  const today = useToday()
  const data = today.data
  const failed = useFirstReadError(today)
  return (
    <div className="size-full overflow-y-auto px-5 py-4">
      <div className="mx-auto max-w-[820px] space-y-3">
        {/* What may need a response comes first; the feed grows, so it comes last. */}
        <SystemChecks retryLabel="Try reading the checks again" />
        {failed && <Problem what="Could not read the check-ins and tests." error={failed} onRetry={() => today.refetch(KEEP_READING)} />}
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
        <DayReplay />
        <Handoffs retryLabel="Try reading the handoffs again" />
        <TeamFeed retryLabel="Try reading the feed again" />
      </div>
    </div>
  )
}

export function TeamPage() {
  const [params] = useSearchParams()
  const [pane, setPane] = usePane(OFFICE_PARAMS.some((p) => params.has(p)) ? OFFICE_FIRST : PANES)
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
            { key: 'now', label: 'Now' },
            { key: 'office', label: 'Office floor' },
            { key: 'sessions', label: 'Sessions' },
            { key: 'tools', label: 'Tool calls' },
            { key: 'history', label: 'History' },
            { key: 'alerts', label: 'Alerts' },
          ]}
        />
      </div>
      <div className="relative min-h-0 flex-1">
        {pane === 'now' && <Now />}
        {pane === 'office' && <OfficeView />}
        {pane === 'sessions' && <AgentsView />}
        {pane === 'tools' && <AgentSwimlanes modes={null} />}
        {pane === 'history' && <History />}
        {pane === 'alerts' && (
          <div className="size-full overflow-y-auto px-5 py-4">
            <div className="mx-auto max-w-[820px]">
              <WakeBudget />
            </div>
          </div>
        )}
      </div>
      <JobLink />
    </section>
  )
}
