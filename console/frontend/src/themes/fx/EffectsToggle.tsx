import { Sparkles } from 'lucide-react'
import { cn } from '../../lib/cn'
import { useTheme } from '../theme'
import { setFxEnabled, useFxEnabled } from './prefs'
import { effectFor } from './registry'

/** Background effects on or off, next to the theme dropdown. Greyed out for a theme that has none. */
export function EffectsToggle() {
  const { id } = useTheme()
  const on = useFxEnabled()
  const none = !effectFor(id)
  return (
    <button
      type="button"
      aria-label="Background effects"
      aria-pressed={on}
      disabled={none}
      title={none ? 'This theme has no background effect' : on ? 'Background effects on' : 'Background effects off'}
      onClick={() => setFxEnabled(!on)}
      className={cn(
        'flex size-[30px] items-center justify-center rounded-md border border-line bg-elevated disabled:opacity-40',
        on && !none ? 'text-accent' : 'text-fg-4',
      )}
    >
      <Sparkles className="size-3.5" aria-hidden />
    </button>
  )
}
