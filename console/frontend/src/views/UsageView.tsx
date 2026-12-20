import { useCallback, useMemo } from 'react'
import { Database, Gauge } from 'lucide-react'
import { useSearchParams } from 'react-router'
import type { UsageResponse } from '../api/types'
import { AntigravityActivity } from '../components/usage/AntigravityActivity'
import { BreakdownList } from '../components/usage/BreakdownList'
import { KpiCard } from '../components/usage/KpiCard'
import { RateLimitGauges } from '../components/usage/RateLimitGauges'
import { StackedBars } from '../components/usage/StackedBars'
import { UsageTable } from '../components/usage/UsageTable'
import { WindowSelector, isWindowDays, type WindowDays } from '../components/usage/WindowSelector'
import { STORE_LABEL, fmtInt, fmtTokens, fmtUsd, modelOrder, sourceParts, todayTotals, windowLabel } from '../components/usage/format'
import { useUsage } from '../components/usage/useUsage'
import { Chip } from '../components/ui/Chip'
import { EmptyState, ErrorState, LoadingState } from '../components/ui/EmptyState'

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

export function UsageView() {
  const [days, setDays] = useWindowDays()
  const usage = useUsage(days)
  const data = usage.data
  const order = useMemo(() => (data ? modelOrder(data) : []), [data])
  const today = useMemo(() => (data ? todayTotals(data) : null), [data])

  const header = (
    <div className="flex items-center gap-3 border-b border-line px-5 py-2.5">
      <h1 className="text-[14px] font-semibold tracking-[-0.01em] text-fg">Usage</h1>
      {data && (
        <span className="text-[12px] text-fg-3">
          {windowLabel(data.window_start, data.window_end)}
          {data.timezone && <span className="text-fg-4"> · {data.timezone}</span>}
        </span>
      )}
      <span className="ml-auto flex items-center gap-3">
        {data && <span className="hidden text-[11px] text-fg-4 lg:inline">stores: {storesLine(data.stores)}</span>}
        <WindowSelector value={days} onChange={setDays} />
      </span>
    </div>
  )

  if (usage.isLoading) {
    return (
      <section aria-label="Usage view" className="flex size-full flex-col">
        {header}
        <LoadingState className="p-6" label="Reading usage stores…" />
      </section>
    )
  }
  if (usage.isError) {
    return (
      <section aria-label="Usage view" className="flex size-full flex-col">
        {header}
        <ErrorState error={usage.error} what="usage" className="m-6" />
      </section>
    )
  }
  if (!data || !today) return null

  const noStores = !Object.values(data.stores).some(Boolean)
  const empty = data.by_model.length === 0

  return (
    <section aria-label="Usage view" data-window-days={days} className="flex size-full flex-col">
      {header}
      {noStores ? (
        <EmptyState
          icon={Database}
          tone="warn"
          title="No usage stores found"
          detail="Looked for ~/.hermes/state.db, ~/.claude/projects, ~/.codex/sessions and ~/.gemini/antigravity-cli/conversation_summaries.db on this machine. Run a Hermes, Claude Code, Codex or Antigravity session and this view fills in on the next poll."
          hint="hermes insights --days 7"
          className="m-6"
        />
      ) : empty ? (
        <div className="flex flex-col gap-4">
          <EmptyState
            icon={Gauge}
            title={`No usage in the last ${days} day${days === 1 ? '' : 's'}`}
            detail={`Stores found: ${storesLine(data.stores)}. Widen the window to see earlier sessions.`}
            className="m-6 mb-0"
          />
          {data.antigravity && (
            <div className="px-6">
              <AntigravityActivity agy={data.antigravity} />
            </div>
          )}
        </div>
      ) : (
        <div className="min-h-0 flex-1 overflow-y-auto">
          <div className="flex flex-col gap-4 p-4 anim-fade-up">
            <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
              <KpiCard
                data-testid="kpi-tokens-today"
                label={today.date ? `Tokens on ${windowLabel(today.date, today.date)}` : 'Tokens today'}
                value={fmtTokens(today.tokens)}
                detail={today.cost != null ? `${fmtUsd(today.cost)} estimated` : today.tokens ? 'cost not estimated' : 'no usage yet'}
              />
              <KpiCard
                data-testid="kpi-tokens-window"
                label={`Tokens in ${days} day${days === 1 ? '' : 's'}`}
                value={fmtTokens(data.totals.tokens_total)}
                tone="accent"
                detail={`${fmtTokens(data.totals.tokens_in)} in · ${fmtTokens(data.totals.tokens_out)} out · ${fmtTokens(data.totals.cache_read)} cache read`}
              />
              <KpiCard
                data-testid="kpi-cost"
                label="Estimated cost"
                value={fmtUsd(data.totals.estimated_cost_usd)}
                tone={data.totals.estimated_cost_usd == null ? 'warn' : 'neutral'}
                detail={
                  data.totals.sessions_without_cost > 0
                    ? `${fmtInt(data.totals.sessions_without_cost)} session${data.totals.sessions_without_cost === 1 ? '' : 's'} without pricing`
                    : 'every session priced by Hermes'
                }
              />
              <KpiCard
                data-testid="kpi-calls"
                label="API calls"
                value={fmtInt(data.totals.api_calls)}
                detail={<span data-testid="kpi-sessions">{fmtInt(data.totals.sessions)} sessions · {fmtTokens(data.totals.reasoning)} reasoning tokens</span>}
              />
            </div>

            <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(300px,1fr)]">
              <section aria-label="Tokens per day" className="glass flex min-w-0 flex-col gap-3 rounded-panel px-4 py-3">
                <header className="flex items-baseline gap-2">
                  <h2 className="text-[12.5px] font-semibold text-fg">Tokens per day</h2>
                  <span className="text-[11px] text-fg-4">stacked by model · Hermes rows land on the day they were last active</span>
                </header>
                <StackedBars usage={data} />
              </section>
              <RateLimitGauges limits={data.rate_limits} />
            </div>

            <UsageTable rows={data.by_model} order={order} />

            <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
              <BreakdownList
                data-testid="usage-by-source"
                title="By source"
                empty="No sessions in this window."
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
                title="By Hermes profile"
                empty="No Hermes sessions in this window."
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
