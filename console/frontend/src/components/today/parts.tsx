import { useId, type ReactNode } from 'react'
import { Link } from 'react-router'
import { cn } from '../../lib/cn'

/** A link to `to` when it is a Console route; otherwise the same box, not clickable. */
export function OpenLink({ to, className, children, ...rest }: { to: string; className?: string; children: ReactNode; 'data-testid'?: string; 'aria-label'?: string }) {
  if (!to.startsWith('/')) {
    return (
      <div className={className} {...rest}>
        {children}
      </div>
    )
  }
  return (
    <Link to={to} className={cn('transition-colors duration-150 hover:border-accent/60 hover:bg-tint/[0.04]', className)} {...rest}>
      {children}
    </Link>
  )
}

/** One part of the page: its heading, and its count (null reads "n/a") as a link to the view that holds the whole list. */
export function Section({ title, count, to, big = false, amber = false, children }: { title: string; count: number | null; to: string; big?: boolean; amber?: boolean; children: ReactNode }) {
  const id = useId()
  return (
    <section aria-labelledby={id} className={cn('rounded-panel border p-3', amber ? 'border-unranked/50 bg-unranked/10 text-unranked' : 'border-line bg-tint/[0.015]')}>
      <header className="mb-2 flex items-baseline gap-2">
        <h2 id={id} className={cn(big ? 'text-[20px] font-semibold tracking-[-0.01em]' : 'text-micro text-fg-2')}>
          {title}
        </h2>
        <Link to={to} aria-label={`${title}: ${count ?? 'n/a'}`} className={cn('font-mono hover:underline', big ? 'text-[20px]' : 'text-[12px] text-fg-3')}>
          {count ?? 'n/a'}
        </Link>
      </header>
      {children}
    </section>
  )
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="px-1 py-1 text-[12.5px] text-fg-3">{children}</p>
}
