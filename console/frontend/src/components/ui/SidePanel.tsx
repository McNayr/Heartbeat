import { useEffect, useRef, type ReactNode } from 'react'
import { X } from 'lucide-react'
import { cn } from '../../lib/cn'

interface SidePanelProps {
  open: boolean
  onClose: () => void
  title: ReactNode
  subtitle?: ReactNode
  header?: ReactNode
  children: ReactNode
  width?: number
  labelledBy?: string
  testId?: string
}

/**
 * Right-side sliding panel (drawer). Focus moves into the panel when it
 * opens; Escape closes; width 420–520 px, clamped on small viewports.
 */
export function SidePanel({ open, onClose, title, subtitle, header, children, width = 480, testId }: SidePanelProps) {
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const el = ref.current
    const first = el?.querySelector<HTMLElement>('[data-autofocus]') ?? el?.querySelector<HTMLElement>('button')
    first?.focus({ preventScroll: true })
  }, [open])

  if (!open) return null

  return (
    <aside
      ref={ref}
      role="dialog"
      aria-modal="false"
      aria-label={typeof title === 'string' ? title : 'Details'}
      data-testid={testId}
      onKeyDown={(e) => {
        if (e.key === 'Escape') {
          e.stopPropagation()
          onClose()
        }
      }}
      className={cn('glass-strong absolute inset-y-3 right-3 z-30 flex flex-col overflow-hidden rounded-panel anim-slide-in')}
      style={{ width: `min(${width}px, calc(100vw - 96px))` }}
    >
      <header className="flex items-start gap-3 border-b border-line px-4 py-3">
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-[15px] font-semibold tracking-[-0.01em] text-fg">{title}</h2>
          {subtitle && <div className="mt-0.5 truncate text-[12px] text-fg-3">{subtitle}</div>}
          {header}
        </div>
        <button
          type="button"
          data-autofocus
          onClick={onClose}
          aria-label="Close panel"
          className="rounded-md border border-transparent p-1 text-fg-3 transition-colors duration-150 hover:border-line-strong hover:bg-white/5 hover:text-fg"
        >
          <X className="size-4" aria-hidden />
        </button>
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto">{children}</div>
    </aside>
  )
}

export function Section({ title, children, className, right }: { title: ReactNode; children: ReactNode; className?: string; right?: ReactNode }) {
  return (
    <section className={cn('px-4 py-3', className)}>
      <div className="mb-1.5 flex items-center justify-between">
        <h3 className="text-micro text-fg-3">{title}</h3>
        {right}
      </div>
      {children}
    </section>
  )
}

export type KeyValueRow = [label: string, value: ReactNode, opts?: { mono?: boolean }]

export function KeyValue({ rows }: { rows: KeyValueRow[] }) {
  return (
    <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-[12.5px]">
      {rows.map(([k, v, opts]) => (
        <div key={k} className="contents">
          <dt className="text-fg-3">{k}</dt>
          <dd className={cn('min-w-0 truncate text-fg-2', opts?.mono && 'font-mono text-[11.5px]')} title={typeof v === 'string' ? v : undefined}>
            {v}
          </dd>
        </div>
      ))}
    </dl>
  )
}
