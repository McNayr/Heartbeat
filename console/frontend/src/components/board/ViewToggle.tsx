import { cn } from '../../lib/cn'

export const BOARD_VIEWS = ['columns', 'list'] as const
export type BoardViewMode = (typeof BOARD_VIEWS)[number]

const LABEL: Record<BoardViewMode, string> = { columns: 'Columns', list: 'List' }

export function ViewToggle({ value, onChange }: { value: BoardViewMode; onChange: (view: BoardViewMode) => void }) {
  return (
    <div role="radiogroup" aria-label="Board layout" className="inline-flex h-7 items-center rounded-md border border-line bg-tint/[0.02] p-0.5">
      {BOARD_VIEWS.map((view) => (
        <button
          key={view}
          type="button"
          role="radio"
          aria-checked={view === value}
          onClick={() => onChange(view)}
          className={cn(
            'h-6 rounded-[5px] px-2.5 text-[11px] leading-none transition-colors duration-150',
            view === value ? 'bg-accent-soft text-fg' : 'text-fg-3 hover:bg-tint/[0.04] hover:text-fg-2',
          )}
        >
          {LABEL[view]}
        </button>
      ))}
    </div>
  )
}
