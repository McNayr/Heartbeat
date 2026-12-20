import { Gauge } from 'lucide-react'
import type { RateLimitBlock, RateLimits } from '../../api/types'
import { Chip } from '../ui/Chip'
import { EmptyState } from '../ui/EmptyState'
import { cn } from '../../lib/cn'
import { absoluteTime, relativeTime } from '../../lib/time'
import { fmtPct } from './format'

const PROVIDER_LABEL: Record<string, string> = { anthropic: 'Anthropic', codex: 'Codex' }

function barColor(pct: number | null): string {
  if (pct == null) return 'var(--color-unknown)'
  if (pct >= 95) return 'var(--color-attention)'
  if (pct >= 75) return 'var(--color-unranked)'
  return 'var(--color-active)'
}

function GaugeBlock({ id, block }: { id: 'anthropic' | 'codex'; block: RateLimitBlock }) {
  const windows = block.windows.length ? block.windows : [{ name: 'weekly', used_percent: block.weekly_pct_used, resets_at: block.resets_at }]
  const headline = block.weekly_pct_used ?? Math.max(-1, ...windows.map((w) => w.used_percent ?? -1))
  const pct = headline >= 0 ? headline : null
  return (
    <div data-testid={`gauge-${id}`} data-pct={pct == null ? '' : String(Math.round(pct))} data-band={block.band ?? ''} className={cn('flex flex-col gap-2 px-4 py-3', block.stale && 'opacity-80')}>
      <div className="flex items-center gap-2">
        <span className="text-[12.5px] font-semibold text-fg">{PROVIDER_LABEL[id] ?? id}</span>
        {block.plan_type && <Chip dot={false}>{block.plan_type}</Chip>}
        {block.band && block.band !== 'normal' && (
          <Chip dot={false} className={cn(block.band === 'exhausted' && 'border-attention/40 text-attention')}>
            {block.band}
          </Chip>
        )}
        {block.stale && (
          <Chip dot={false} className="border-unranked/40 text-unranked" title={block.observed_at ? `last observed ${absoluteTime(block.observed_at)}` : undefined}>
            stale
          </Chip>
        )}
        <span className="ml-auto font-mono text-[18px] leading-none font-medium tabular-nums text-fg">{fmtPct(pct, 0)}</span>
      </div>
      <ul className="flex flex-col gap-1.5">
        {windows.map((w) => (
          <li key={w.name} className="flex flex-col gap-1">
            <span className="flex items-center justify-between text-[11px]">
              <span className="font-mono text-fg-2">{w.name}</span>
              <span className="text-fg-3">
                {w.used_percent != null ? `${fmtPct(w.used_percent, 0)} used` : 'no data'}
                {w.resets_at && (
                  <span title={absoluteTime(w.resets_at)}>
                    {' '}
                    · resets {relativeTime(w.resets_at)}
                  </span>
                )}
              </span>
            </span>
            <span className="h-1.5 w-full overflow-hidden rounded-full bg-white/[0.06]" role="progressbar" aria-label={`${PROVIDER_LABEL[id] ?? id} ${w.name} used`} aria-valuemin={0} aria-valuemax={100} aria-valuenow={w.used_percent ?? undefined}>
              <span className="block h-full rounded-full transition-[width] duration-300" style={{ width: `${Math.max(0, Math.min(100, w.used_percent ?? 0))}%`, background: barColor(w.used_percent) }} />
            </span>
          </li>
        ))}
      </ul>
      {block.observed_at && <span className="text-[10.5px] text-fg-4">observed {relativeTime(block.observed_at)}</span>}
    </div>
  )
}

/** Anthropic weekly + Codex 5h/weekly windows from hermes-bag; a failed probe gets the command to run. */
export function RateLimitGauges({ limits }: { limits: RateLimits }) {
  if (!limits.available || (!limits.anthropic && !limits.codex)) {
    const reasons = Object.entries(limits.errors ?? {})
      .filter(([, v]) => v)
      .map(([k, v]) => `${k}: ${v}`)
    return (
      <div data-testid="rate-limits-unavailable">
        <EmptyState
          icon={Gauge}
          tone="warn"
          title="Rate limits unavailable"
          detail={reasons.length ? reasons.join(' · ') : 'hermes-bag did not report any rate-limit window.'}
          hint="cd $HEARTBEAT_HOME/hermes-bag && python -m hermes_bag.cli usage --format json"
          className="max-w-none"
        />
      </div>
    )
  }
  return (
    <section aria-label="Rate limits" className="glass flex flex-col divide-y divide-line rounded-panel">
      <header className="flex items-center gap-2 px-4 py-2.5">
        <Gauge className="size-3.5 text-fg-3" aria-hidden />
        <h2 className="text-[12.5px] font-semibold text-fg">Rate limits</h2>
        <span className="ml-auto text-[10.5px] text-fg-4">via hermes-bag</span>
      </header>
      {limits.anthropic && <GaugeBlock id="anthropic" block={limits.anthropic} />}
      {limits.codex && <GaugeBlock id="codex" block={limits.codex} />}
    </section>
  )
}
