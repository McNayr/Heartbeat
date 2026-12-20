import { cn } from '../../lib/cn'

export const WINDOWS = [1, 7, 30, 90] as const
export type WindowDays = (typeof WINDOWS)[number]

export function isWindowDays(n: number): n is WindowDays {
  return (WINDOWS as readonly number[]).includes(n)
}

/** Segmented control (radiogroup) for the usage window; the active choice is accent-tinted. */
export function WindowSelector({ value, onChange }: { value: WindowDays; onChange: (days: WindowDays) => void }) {
  return (
    <div role="radiogroup" aria-label="Window" className="inline-flex h-7 items-center rounded-md border border-line bg-white/[0.02] p-0.5">
      {WINDOWS.map((days) => {
        const active = days === value
        return (
          <button
            key={days}
            type="button"
            role="radio"
            aria-checked={active}
            aria-label={`${days} day${days === 1 ? '' : 's'}`}
            onClick={() => onChange(days)}
            className={cn(
              'h-6 rounded-[5px] px-2.5 font-mono text-[11px] leading-none transition-colors duration-150',
              active ? 'bg-accent-soft text-fg' : 'text-fg-3 hover:bg-white/[0.04] hover:text-fg-2',
            )}
          >
            {days}d
          </button>
        )
      })}
    </div>
  )
}
