/** One panel of Today. Its heading is the answer in words; `label` names the topic for screen readers. */
import type { ReactNode } from 'react'

export function Panel({ label, title, children }: { label: string; title: string; children?: ReactNode }) {
  return (
    <section aria-label={label} className="glass flex min-w-0 flex-col gap-2 rounded-panel p-3">
      <h2 className="text-[15px] font-semibold text-fg">{title}</h2>
      {children}
    </section>
  )
}

export const MORE = 'text-[12px] text-fg-3 hover:text-fg hover:underline'
