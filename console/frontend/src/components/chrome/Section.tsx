import type { ReactNode } from 'react'
import { cn } from '../../lib/cn'

interface SectionProps {
  title: string
  hint?: ReactNode
  right?: ReactNode
  children: ReactNode
  className?: string
  'data-testid'?: string
}

/** A hairline panel with a lit tick before its title. The children bring their own padding. */
export function Section({ title, hint, right, children, className, 'data-testid': testId }: SectionProps) {
  return (
    <section aria-label={title} data-testid={testId} className={cn('glass flex min-w-0 flex-col rounded-panel', className)}>
      <header className="flex flex-wrap items-baseline gap-x-2 px-4 py-2.5">
        <span aria-hidden className="h-3 w-0.5 self-center rounded-full bg-accent" />
        <h2 className="text-[12.5px] font-semibold text-fg">{title}</h2>
        {hint && <span className="text-[11px] text-fg-4">{hint}</span>}
        {right && <span className="ml-auto">{right}</span>}
      </header>
      {children}
    </section>
  )
}
