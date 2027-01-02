import { KEEP_READING } from '../api/queries'
import { useCallback, useMemo } from 'react'
import { Database, Gauge } from 'lucide-react'
import { useSearchParams } from 'react-router'
import type { UsageResponse } from '../api/types'
import { AntigravityActivity } from '../components/usage/AntigravityActivity'
import { BreakdownList } from '../components/usage/BreakdownList'
import { PageHeader } from '../components/chrome/PageHeader'
import { Section } from '../components/chrome/Section'
import { Freshness, useReadingOld } from '../components/page/Freshness'
import { OfflineLine } from '../components/page/OfflineLine'
import { StatTile } from '../components/chrome/StatTile'
import { RateLimitGauges } from '../components/usage/RateLimitGauges'
import { RecordsPanel } from '../components/usage/RecordsPanel'
import { RECORD_KINDS, usageRecords, type RecordKind } from '../components/usage/records'
import { useFirstReadError } from '../lib/keptError'
import { useUrlParam } from '../lib/urlState'
import { StackedBars } from '../components/usage/StackedBars'
import { UsageTable } from '../components/usage/UsageTable'
import { WindowSelector, isWindowDays, type WindowDays } from '../components/usage/WindowSelector'
import { STORE_LABEL, fmtInt, fmtTokens, fmtUsd, modelOrder, sourceParts, todayTotals, windowDates, windowLabel } from '../components/usage/format'
import { useUsage } from '../components/usage/useUsage'
import { ValuePanel } from '../components/value/ValuePanel'
import { storeNames, useUsageValue, weekWords } from '../components/value/value'
import { Chip } from '../components/ui/Chip'
import { EmptyState, ErrorState, LoadingState } from '../components/ui/EmptyState'
import { SidePanel } from '../components/ui/SidePanel'

const USAGE_OLD_MS = 10 * 60_000

function useWindowDays(): [WindowDays, (d: WindowDays) => void] {
  const [params, setParams] = useSearchParams()
  const raw = Number(params.get('days'))
  const days: WindowDays = isWindowDays(raw) ? raw : 7
  const setDays = useCallback(
    (d: WindowDays) => {
      const next = new URLSearchParams(params)
      if (d === 7) next.delete('days')
      else next.set('days', String(d))
      setParams(next, { replace: true })
    },
    [params, setParams],
  )
  return [days, setDays]
}

function storesLine(stores: UsageResponse['stores']): string {
  const found = Object.entries(stores)
    .filter(([, ok]) => ok)
    .map(([k]) => STORE_LABEL[k] ?? k)
  return found.length ? found.join(', ') : 'none'
}

/** A window whose first read failed. Key it by the window, so one window's kept error is not shown under another. */
function FirstReadFailed({ usage }: { usage: ReturnType<typeof useUsage> }) {
  const failed = useFirstReadError(usage)
  return failed && <ErrorState error={failed} what="usage" className="m-6" />
}

export function UsageView() {
  const [days, setDays] = useWindowDays()
  const usage = useUsage(days)
  const value = useUsageValue() // the same reading ValuePanel shows
  const data = usage.data
  const paused = usage.fetchStatus === 'paused'
  const age = useReadingOld(usage.dataUpdatedAt, { limit: USAGE_OLD_MS, paused })
  const order = useMemo(() => (data ? modelOrder(data) : []), [data])
  const today = useMemo(() => (data ? todayTotals(data) : null), [data])

  // The open records live in the URL (?show=), so a reload or a link lands on them.
  const [show, setShow] = useUrlParam<RecordKind | 'none'>('show', 'none', ['none', ...RECORD_KINDS])
  const toggle = (kind: RecordKind) => setShow(show === kind ? 'none' : kind)
  const tile = (kind: RecordKind) => ({ expanded: show === kind, onOpen: () => toggle(kind) })

  const header = (
    <PageHeader
      title="Usage"
      meta={
        data && (
          <>
            {windowLabel(data.window_start, data.window_end)}
            {data.timezone && <span className="text-fg-4"> · {data.timezone}</span>}
          </>
        )
      }
      actions={
        <>
          {data && <span className="hidden text-[11px] text-fg-4 lg:inline">stores: {storesLine(data.stores)}</span>}
          <WindowSelector value={days} onChange={setDays} />
        </>
      }
    />
  )

  // A failed refresh keeps the numbers: the error takes the page only when this window was never read.
  // Finished with no data means it failed, and it stays failed while it is asked again.
  if (!data && usage.isFetched) {
    return (
      <section aria-label="Usage view" className="flex size-full flex-col">
        {header}
        <FirstReadFailed key={days} usage={usage} />
      </section>
    )
  }
  // Offline, nothing is asked, so nothing is loading.
  if (!data && paused) {
    return (
      <section aria-label="Usage view" className="flex size-full flex-col">
        {header}
        <OfflineLine className="px-5 py-2" />
      </section>
    )
  }
  if (usage.isLoading) {
    return (
      <section aria-label="Usage view" className="flex size-full flex-col">
        {header}
        <LoadingState className="p-6" label="Reading usage stores…" />
      </section>
    )
  }
  if (!data || !today) return null

  const noStores = !Object.values(data.stores).some(Boolean)
  const empty = data.by_model.length === 0
  const dates = windowDates(data)
  // A failed, old or paused reading is not what is there now: its zeros and "nothing" say nothing.
  const notCurrent = usage.isError || age.old
  // A store that could not be read leaves every sum short: a 0, "none" or "every" then says nothing.
  const unread = data.unread ?? []
  const short = unread.length > 0
  const who = storeNames(unread)
  const count = (n: number, format: (n: number) => string) => (short && !n ? 'unknown' : format(n))
  const noCost = short && !data.totals.estimated_cost_usd
  const records = show !== 'none' && !noStores && !empty ? usageRecords(show, data) : null
  const recordsShort = short && records !== null && !show.startsWith('limit-')

  return (
    <section aria-label="Usage view" data-window-days={days} className="relative flex size-full flex-col">
      {header}
      <div className="px-5 pt-2 empty:hidden">
        <Freshness at={data.generated_at} received={usage.dataUpdatedAt} limit={USAGE_OLD_MS} failed={usage.isError} paused={paused} old={age.old} onRetry={() => usage.refetch(KEEP_READING)} />
      </div>
      {short && (
        <p data-testid="usage-unread" className="px-5 pt-2 text-[12.5px] text-attention">
          {who} could not be read in full; totals are incomplete. This covers the tokens, cost, calls and sessions for {dates} in the tiles, chart, table and lists.
        </p>
      )}
      {records &&
        (recordsShort && records.rows.length === 0 ? (
          <SidePanel open onClose={() => setShow('none')} title={records.title} testId="usage-records" width={520}>
            <p className="px-4 py-3 text-[12px] text-fg-3">Rows unknown: {who} could not be read in full.</p>
          </SidePanel>
        ) : (
          <RecordsPanel records={recordsShort ? { ...records, note: `${who} could not be read in full, so rows may be missing. ${records.note}` } : records} onClose={() => setShow('none')} />
        ))}
      {notCurrent && noStores ? (
        <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-6">
          <EmptyState icon={Gauge} tone="warn" title="Usage unknown" detail="The last reading of usage had none, and it is not current." className="shrink-0" />
          <ValuePanel />
        </div>
      ) : noStores ? (
        <EmptyState
          icon={Database}
          tone="warn"
          title="No usage stores found"
          detail="Looked for ~/.hermes/state.db, ~/.claude/projects, ~/.codex/sessions and ~/.gemini/antigravity-cli/conversation_summaries.db on this machine. Run a Hermes, Claude Code, Codex or Antigravity session and this view fills in on the next poll."
          hint="hermes insights --days 7"
          className="m-6"
        />
      ) : empty ? (
        <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto pb-4">
          <EmptyState
            icon={Gauge}
            tone={notCurrent || short ? 'warn' : undefined}
            title={notCurrent || short ? 'Usage unknown' : `No usage in the last ${days} day${days === 1 ? '' : 's'}`}
            detail={
              notCurrent
                ? 'The last reading of usage had none, and it is not current.'
                : short
                  ? `${who} could not be read in full, so what was used ${dates} is not known.`
                  : `Looked at ${dates}. Stores found: ${storesLine(data.stores)}. Widen the window to see earlier sessions.`
            }
            className="m-6 mb-0 shrink-0"
          />
          <div className="flex flex-col gap-4 px-6">
            <ValuePanel />
            {(value.data?.by_model ?? []).length > 0 && <UsageTable rows={[]} order={order} dates={dates} unread={unread} notCurrent={notCurrent} value={value.data} valueLoading={false} />}
          </div>
          {data.antigravity && (
            <div className="px-6">
              <AntigravityActivity agy={data.antigravity} />
            </div>
          )}
        </div>
      ) : (
        <div className="min-h-0 flex-1 overflow-y-auto">
          <div className="flex flex-col gap-4 p-4 anim-fade-up">
            <ValuePanel />
            {/* The card's week ends at its reading (usage_value.py); /api/usage counts calendar days (sources/usage.py). */}
            {value.data && value.data.tokens !== null && (
              <p data-testid="usage-two-totals" className="px-1 text-[12px] text-fg-3">
                The token total in “What the tokens bought” counts tokens used {weekWords(value.data)}. The tiles and chart below go by calendar day: {dates}. So the totals can differ. Both include text read again from the cache.
              </p>
            )}
            <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
              <StatTile
                data-testid="kpi-tokens-today"
                {...tile('today')}
                label={today.date ? `Tokens on ${windowLabel(today.date, today.date)}` : 'Tokens today'}
                value={(notCurrent || short) && !today.tokens ? 'unknown' : today.date ? fmtTokens(today.tokens) : 'n/a'}
                detail={
                  short && !today.tokens
                    ? `${who} could not be read in full`
                    : today.cost != null
                      ? `${fmtUsd(today.cost)} estimated`
                      : today.tokens
                        ? 'cost not estimated'
                        : notCurrent
                          ? 'the usage reading is not current'
                          : 'no usage yet'
                }
              />
              <StatTile
                data-testid="kpi-tokens-window"
                {...tile('window')}
                label={`Tokens, ${dates}`}
                value={count(data.totals.tokens_total, fmtTokens)}
                tone="accent"
                detail={`${count(data.totals.tokens_in, fmtTokens)} in · ${count(data.totals.tokens_out, fmtTokens)} out · ${count(data.totals.cache_read, fmtTokens)} cache read`}
              />
              <StatTile
                data-testid="kpi-cost"
                {...tile('cost')}
                label="Estimated cost"
                value={noCost ? 'unknown' : fmtUsd(data.totals.estimated_cost_usd)}
                tone={data.totals.estimated_cost_usd == null || noCost ? 'warn' : 'neutral'}
                detail={
                  data.totals.sessions_without_cost > 0
                    ? `${fmtInt(data.totals.sessions_without_cost)} session${data.totals.sessions_without_cost === 1 ? '' : 's'} without pricing`
                    : short
                      ? `${who} could not be read in full`
                      : 'every session priced by Hermes'
                }
              />
              <StatTile
                data-testid="kpi-calls"
                {...tile('calls')}
                label="API calls"
                value={count(data.totals.api_calls, fmtInt)}
                detail={<span data-testid="kpi-sessions">{count(data.totals.sessions, fmtInt)} sessions · {count(data.totals.reasoning, fmtTokens)} reasoning tokens</span>}
              />
            </div>

            <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(300px,1fr)]">
              <Section title="Tokens per day" hint="stacked by model · Hermes rows land on the day they were last active">
                <div className="px-4 pb-3">
                  <StackedBars usage={data} notCurrent={notCurrent} />
                </div>
              </Section>
              <RateLimitGauges limits={data.rate_limits} onOpen={(id) => toggle(`limit-${id}`)} />
            </div>

            <UsageTable rows={data.by_model} order={order} dates={dates} unread={unread} notCurrent={notCurrent} value={value.data} valueLoading={value.isLoading} />

            <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
              <BreakdownList
                data-testid="usage-by-source"
                unread={unread}
                title={`By source, ${dates}`}
                empty={notCurrent || short ? 'Sessions unknown.' : 'No sessions in this window.'}
                items={data.by_source.map((s) => {
                  const parts = sourceParts(s.source)
                  return {
                    key: s.source,
                    label: (
                      <>
                        <Chip dot={false} className="h-[18px] px-1.5 text-[10px]">
                          {STORE_LABEL[parts.store] ?? parts.store}
                        </Chip>
                        <span className="truncate font-mono text-[11.5px]">{parts.label}</span>
                      </>
                    ),
                    sessions: s.sessions,
                    tokens_total: s.tokens_total,
                    estimated_cost_usd: s.estimated_cost_usd,
                    share_pct: s.share_pct,
                  }
                })}
              />
              <BreakdownList
                data-testid="usage-by-profile"
                unread={unread}
                title={`By Hermes profile, ${dates}`}
                empty={notCurrent || unread.includes('hermes') ? 'Hermes sessions unknown.' : 'No Hermes sessions in this window.'}
                items={data.by_profile.map((p) => ({
                  key: p.profile,
                  label: <span className="truncate font-mono text-[11.5px]">{p.profile}</span>,
                  sessions: p.sessions,
                  tokens_total: p.tokens_total,
                  estimated_cost_usd: p.estimated_cost_usd,
                  share_pct: p.share_pct,
                }))}
              />
            </div>
            {data.antigravity && <AntigravityActivity agy={data.antigravity} />}
            <p className="px-1 text-[10.5px] text-fg-4">
              Costs come from Hermes&apos; own estimates (<span className="font-mono">session_model_usage</span>); Claude Code and Codex transcripts carry no pricing, so their
              cost is shown as n/a rather than guessed. Codex totals are the last cumulative snapshot per session.
            </p>
          </div>
        </div>
      )}
    </section>
  )
}
