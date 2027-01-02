import type { ReactNode } from 'react'

/** The one header every page shares: a light title, a line about what is shown, and the page's controls. */
export function PageHeader({ title, meta, actions }: { title: string; meta?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="flex flex-wrap items-baseline gap-x-3 gap-y-1 border-b border-line px-5 py-3">
      <h1 className="text-[24px] leading-tight font-light tracking-[-0.02em] text-fg">{title}</h1>
      {meta && <div className="text-[12px] text-fg-3">{meta}</div>}
      {actions && <div className="ml-auto flex items-center gap-3 self-center">{actions}</div>}
    </header>
  )
}
