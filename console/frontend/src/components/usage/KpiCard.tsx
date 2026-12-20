import type { ReactNode } from 'react'
import { cn } from '../../lib/cn'

interface KpiCardProps {
  label: string
  value: string
  detail?: ReactNode
  tone?: 'neutral' | 'accent' | 'warn'
  'data-testid'?: string
}

/** Quiet number tile: big tabular figure, small sentence-case label, one line of context. */
export function KpiCard({ label, value, detail, tone = 'neutral', 'data-testid': testId }: KpiCardProps) {
  return (
    <div
      data-testid={testId}
      className={cn('glass flex min-w-0 flex-col gap-1 rounded-card px-4 py-3', tone === 'warn' && 'border-unranked/30')}
    >
      <span className="text-[11.5px] text-fg-3">{label}</span>
      <span
        className={cn(
          'font-mono text-[22px] leading-none font-medium tracking-[-0.02em] text-fg',
          tone === 'accent' && 'text-accent-strong',
          tone === 'warn' && 'text-unranked',
        )}
      >
        {value}
      </span>
      {detail && <span className="truncate text-[11px] text-fg-4">{detail}</span>}
    </div>
  )
}
