import type { ReactNode } from 'react'
import { cn } from '../../lib/cn'

interface StatTileProps {
  label: string
  value: string
  detail?: ReactNode
  tone?: 'neutral' | 'accent' | 'warn'
  /** Whether the records this tile opens are showing. */
  expanded: boolean
  /** Opens (or closes) the records behind the number. Required: no number without its rows. */
  onOpen: () => void
  'data-testid'?: string
}

/** A large light numeral with its label and one line of context; clicking it shows what is behind it. */
export function StatTile({ label, value, detail, tone = 'neutral', expanded, onOpen, 'data-testid': testId }: StatTileProps) {
  return (
    <button
      type="button"
      data-testid={testId}
      aria-expanded={expanded}
      onClick={onOpen}
      title="Show the records behind this number"
      className={cn(
        'glass flex min-w-0 flex-col items-start gap-1.5 rounded-card px-4 py-3 text-left transition-colors duration-150 hover:border-line-strong hover:bg-tint/[0.045]',
        tone === 'warn' && 'border-unranked/30',
        expanded && 'border-accent',
      )}
    >
      <span className="text-[11.5px] text-fg-3">{label}</span>
      <span
        className={cn(
          'text-[36px] leading-none font-light tracking-[-0.02em] tabular-nums text-fg',
          tone === 'accent' && 'text-accent-strong',
          tone === 'warn' && 'text-unranked',
        )}
      >
        {value}
      </span>
      {detail && <span className="w-full truncate text-[11px] text-fg-4">{detail}</span>}
    </button>
  )
}
