import type { ReactNode } from 'react'
import { cn } from '../../lib/cn'
import type { Tone } from '../../lib/status'

interface ChipProps {
  tone?: Tone
  className?: string
  children?: ReactNode
  dot?: boolean
  pulse?: boolean
  title?: string
  'data-testid'?: string
}

/** Small bordered status pill. With `tone` it takes the tone colours. */
export function Chip({ tone, className, children, dot = true, pulse = false, title, 'data-testid': testId }: ChipProps) {
  return (
    <span
      title={title}
      data-tone={tone?.label}
      data-testid={testId}
      className={cn(
        'inline-flex h-[20px] items-center gap-1.5 rounded-full border px-2 text-[11px] font-medium leading-none whitespace-nowrap',
        tone ? tone.chip : 'border-line-strong bg-white/5 text-fg-2',
        tone?.attention && 'anim-attention',
        className,
      )}
    >
      {dot && (
        <span
          aria-hidden
          className={cn('inline-block size-1.5 rounded-full', pulse && 'anim-pulse')}
          style={{ background: tone?.color ?? 'currentColor' }}
        />
      )}
      {children ?? tone?.label}
    </span>
  )
}

export function Kbd({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <kbd
      className={cn(
        'inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-[4px] border border-line-strong bg-white/5 px-1 font-mono text-[10.5px] text-fg-3',
        className,
      )}
    >
      {children}
    </kbd>
  )
}
