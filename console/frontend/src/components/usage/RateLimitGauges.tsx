import { Gauge as GaugeIcon } from 'lucide-react'
import type { RateLimitBlock, RateLimits } from '../../api/types'
import { Gauge } from '../chrome/Gauge'
import { Section } from '../chrome/Section'
import { Chip } from '../ui/Chip'
import { EmptyState } from '../ui/EmptyState'
import { cn } from '../../lib/cn'
import { absoluteTime, relativeTime } from '../../lib/time'

type ProviderId = 'anthropic' | 'codex'

const PROVIDER_LABEL: Record<ProviderId, string> = { anthropic: 'Anthropic', codex: 'Codex' }
const PROVIDERS: readonly ProviderId[] = ['anthropic', 'codex']
const NOT_FOUND: Record<ProviderId, string> = { anthropic: 'Claude Code was not found on this machine', codex: 'not found on this machine' }

function ringColor(pct: number | null): string {
  if (pct == null) return 'var(--color-unknown)'
  if (pct >= 95) return 'var(--color-attention)'
  if (pct >= 75) return 'var(--color-unranked)'
  return 'var(--color-active)'
}

function GaugeBlock({ id, block, onOpen }: { id: ProviderId; block: RateLimitBlock; onOpen: (id: ProviderId) => void }) {
  const windows = block.windows.length ? block.windows : [{ name: 'weekly', used_percent: block.weekly_pct_used, resets_at: block.resets_at }]
  const headline = block.weekly_pct_used ?? Math.max(-1, ...windows.map((w) => w.used_percent ?? -1))
  const pct = headline >= 0 ? headline : null
  return (
    <div data-testid={`gauge-${id}`} data-pct={pct == null ? '' : String(Math.round(pct))} data-band={block.band ?? ''} className={cn('flex flex-col gap-2 px-4 py-3', block.stale && 'opacity-80')}>
      <div className="flex items-center gap-2">
        <span className="text-[12.5px] font-semibold text-fg">{PROVIDER_LABEL[id]}</span>
        {block.plan_type && <Chip dot={false}>{block.plan_type}</Chip>}
        {block.band && block.band !== 'normal' && (
          <Chip dot={false} className={cn(block.band === 'exhausted' && 'border-attention/40 text-attention')}>
            {block.band}
          </Chip>
        )}
        {block.stale && (
          <Chip dot={false} className="border-unranked/40 text-unranked" title={block.observed_at ? `last observed ${absoluteTime(block.observed_at)}` : undefined}>
            old
          </Chip>
        )}
        <button
          type="button"
          onClick={() => onOpen(id)}
          aria-label={`Show the ${PROVIDER_LABEL[id]} limit reading`}
          className="ml-auto text-[11px] text-fg-3 underline underline-offset-2 hover:text-fg"
        >
          reading
        </button>
      </div>
      <ul className="flex flex-wrap justify-around gap-3">
        {windows.map((w) => (
          <li key={w.name} className="flex flex-col items-center gap-0.5 text-center">
            {/* The button lies over the ring: inside a button the progressbar would lose its meaning to screen readers. */}
            <span className="relative">
              <Gauge label={`${PROVIDER_LABEL[id]} ${w.name} used`} percent={w.used_percent} color={ringColor(w.used_percent)} />
              <button type="button" onClick={() => onOpen(id)} aria-label={`Open the ${PROVIDER_LABEL[id]} ${w.name} reading`} className="absolute inset-0 rounded-full" />
            </span>
            <span className="font-mono text-[11px] text-fg-2">{w.name}</span>
            {w.resets_at && (
              <span className="text-[10.5px] text-fg-3" title={absoluteTime(w.resets_at)}>
                resets {relativeTime(w.resets_at)}
              </span>
            )}
          </li>
        ))}
      </ul>
      {block.observed_at && <span className="text-[10.5px] text-fg-4">observed {relativeTime(block.observed_at)}</span>}
    </div>
  )
}

/** Anthropic weekly + Codex 5h/weekly windows from hermes-bag, the person's own plan first. A failed probe gets the
 * command to run; a runtime whose command was not found is only said to be not found. */
export function RateLimitGauges({ limits, onOpen }: { limits: RateLimits; onOpen: (id: ProviderId) => void }) {
  const order = limits.order ?? PROVIDERS
  const absent = order.filter((id) => limits.absent?.includes(id))
  const absentLines = absent.map((id) => `${PROVIDER_LABEL[id]}: ${NOT_FOUND[id]}`)
  if (!limits.available || (!limits.anthropic && !limits.codex)) {
    if (absent.length === PROVIDERS.length) {
      return (
        <div data-testid="rate-limits-unavailable">
          <EmptyState icon={GaugeIcon} title="No plan limits to show" detail="Neither Claude Code nor Codex was found on this machine." className="max-w-none" />
        </div>
      )
    }
    const reasons = Object.entries(limits.errors ?? {})
      .filter(([, v]) => v)
      .map(([k, v]) => `${k}: ${v}`)
    const runtime = absent.includes('anthropic') ? '--runtime codex ' : ''
    return (
      <div data-testid="rate-limits-unavailable">
        <EmptyState
          icon={GaugeIcon}
          tone="warn"
          title="Rate limits unavailable"
          detail={[...(reasons.length ? reasons : ['hermes-bag did not report any rate-limit window.']), ...absentLines].join(' · ')}
          hint={`python -m hermes_bag.cli usage ${runtime}--format json   (run in your hermes-bag checkout)`}
          className="max-w-none"
        />
      </div>
    )
  }
  return (
    <Section title="Rate limits" right={<span className="text-[10.5px] text-fg-4">via hermes-bag</span>} className="divide-y divide-line">
      {order.map((id) => {
        const block = limits[id]
        if (block) return <GaugeBlock key={id} id={id} block={block} onOpen={onOpen} />
        if (absent.includes(id)) {
          return (
            <p key={id} data-testid={`gauge-${id}-absent`} className="px-4 py-3 text-[12px] text-fg-3">
              {PROVIDER_LABEL[id]}: {NOT_FOUND[id]}
            </p>
          )
        }
        return (
          <p key={id} data-testid={`gauge-${id}-missing`} className="px-4 py-3 text-[12px] text-fg-3">
            {PROVIDER_LABEL[id]}: n/a · {limits.errors?.[id] ?? 'no window reported'}
          </p>
        )
      })}
    </Section>
  )
}
