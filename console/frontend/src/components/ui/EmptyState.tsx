import type { ReactNode } from 'react'
import { AlertTriangle, Loader2, type LucideIcon } from 'lucide-react'
import { cn } from '../../lib/cn'
import { isApiError } from '../../api/queries'

interface EmptyStateProps {
  icon?: LucideIcon
  title: string
  detail?: ReactNode
  hint?: ReactNode
  tone?: 'neutral' | 'warn' | 'error'
  className?: string
  children?: ReactNode
}

/** Designed empty / unavailable state. Always data-driven, never lorem. */
export function EmptyState({ icon: Icon, title, detail, hint, tone = 'neutral', className, children }: EmptyStateProps) {
  return (
    <div
      role="status"
      className={cn(
        'glass flex max-w-[520px] flex-col items-start gap-2 rounded-panel px-5 py-4 anim-fade-up',
        tone === 'warn' && 'border-unranked/30',
        tone === 'error' && 'border-attention/40',
        className,
      )}
    >
      <div className="flex items-center gap-2">
        {Icon && (
          <Icon
            className={cn('size-4', tone === 'warn' && 'text-unranked', tone === 'error' && 'text-attention', tone === 'neutral' && 'text-fg-3')}
            aria-hidden
          />
        )}
        <h3 className="text-[13.5px] font-semibold text-fg">{title}</h3>
      </div>
      {detail && <p className="text-[12.5px] leading-relaxed text-fg-2">{detail}</p>}
      {hint && <div className="font-mono text-[11.5px] leading-relaxed text-fg-3">{hint}</div>}
      {children}
    </div>
  )
}

export function LoadingState({ label = 'Loading…', className }: { label?: string; className?: string }) {
  return (
    <div role="status" aria-live="polite" className={cn('flex items-center gap-2 text-[12.5px] text-fg-3', className)}>
      <Loader2 className="size-3.5 animate-spin" aria-hidden />
      {label}
    </div>
  )
}

export function ErrorState({ error, what, className }: { error: unknown; what: string; className?: string }) {
  const status = isApiError(error) ? error.status : null
  const message = error instanceof Error ? error.message : String(error)
  const offline = !isApiError(error)
  return (
    <EmptyState
      icon={AlertTriangle}
      tone="error"
      title={offline ? `Backend unreachable while loading ${what}` : `Could not load ${what}${status ? ` (${status})` : ''}`}
      detail={offline ? 'The API did not answer. Start the backend and this view will recover on the next poll.' : message}
      hint={offline ? 'cd $HEARTBEAT_HOME/console && scripts/dev.sh' : undefined}
      className={className}
    />
  )
}
