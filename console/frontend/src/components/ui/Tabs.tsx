import { useId, type ReactNode } from 'react'
import { cn } from '../../lib/cn'

export interface TabItem<K extends string> {
  key: K
  label: ReactNode
  count?: number | null
  dotColor?: string
  disabled?: boolean
}

interface TabsProps<K extends string> {
  items: TabItem<K>[]
  value: K
  onChange: (k: K) => void
  label: string
  size?: 'sm' | 'md'
  className?: string
}

/** Accessible tablist (arrow keys move, Enter/Space select). */
export function Tabs<K extends string>({ items, value, onChange, label, size = 'md', className }: TabsProps<K>) {
  const id = useId()
  const onKey = (e: React.KeyboardEvent, idx: number) => {
    if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return
    e.preventDefault()
    const dir = e.key === 'ArrowRight' ? 1 : -1
    let next = idx
    for (let i = 0; i < items.length; i++) {
      next = (next + dir + items.length) % items.length
      if (!items[next]!.disabled) break
    }
    onChange(items[next]!.key)
    const el = document.getElementById(`${id}-tab-${items[next]!.key}`)
    el?.focus()
  }
  return (
    <div role="tablist" aria-label={label} className={cn('flex items-center gap-1 rounded-lg bg-white/[0.03] p-0.5', className)}>
      {items.map((it, idx) => {
        const active = it.key === value
        return (
          <button
            key={it.key}
            id={`${id}-tab-${it.key}`}
            role="tab"
            type="button"
            aria-selected={active}
            aria-controls={`${id}-panel-${it.key}`}
            tabIndex={active ? 0 : -1}
            disabled={it.disabled}
            onClick={() => onChange(it.key)}
            onKeyDown={(e) => onKey(e, idx)}
            className={cn(
              'inline-flex items-center gap-1.5 rounded-md border border-transparent font-medium whitespace-nowrap transition-colors duration-150',
              size === 'md' ? 'h-7 px-2.5 text-[12.5px]' : 'h-6 px-2 text-[11.5px]',
              active ? 'border-line-strong bg-elevated text-fg shadow-sm' : 'text-fg-3 hover:bg-white/[0.04] hover:text-fg-2',
              it.disabled && 'opacity-40',
            )}
          >
            {it.dotColor && <span aria-hidden className="size-1.5 rounded-full" style={{ background: it.dotColor }} />}
            {it.label}
            {it.count != null && (
              <span className={cn('rounded-full px-1.5 font-mono text-[10px] leading-4', active ? 'bg-white/10 text-fg-2' : 'bg-white/5 text-fg-3')}>
                {it.count}
              </span>
            )}
          </button>
        )
      })}
    </div>
  )
}
