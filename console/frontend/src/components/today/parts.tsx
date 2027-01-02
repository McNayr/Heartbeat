import type { ReactNode } from 'react'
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

export function Empty({ children }: { children: ReactNode }) {
  return <p className="px-1 py-1 text-[12.5px] text-fg-3">{children}</p>
}
