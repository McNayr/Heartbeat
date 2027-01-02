const RADIUS = 40
const CIRCUMFERENCE = 2 * Math.PI * RADIUS
/** The ring covers 270°, open at the bottom. */
const ARC = CIRCUMFERENCE * 0.75

interface GaugeProps {
  /** Accessible name of the reading. */
  label: string
  /** 0–100; null = no reading, shown as "n/a". */
  percent: number | null
  /** CSS colour (a theme token) of the filled arc. */
  color?: string
  size?: number
}

export function Gauge({ label, percent, color = 'var(--color-accent)', size = 96 }: GaugeProps) {
  const filled = percent == null ? 0 : Math.max(0, Math.min(100, percent))
  const ring = { cx: 50, cy: 50, r: RADIUS, fill: 'none', strokeWidth: 6, strokeLinecap: 'round' as const, transform: 'rotate(135 50 50)' }
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={percent ?? undefined}
      aria-valuetext={percent == null ? 'n/a' : undefined}
      className="relative shrink-0"
      style={{ width: size, height: size }}
    >
      <svg viewBox="0 0 100 100" className="size-full" aria-hidden>
        <circle data-arc="track" {...ring} stroke="var(--color-line-strong)" strokeDasharray={`${ARC} ${CIRCUMFERENCE}`} />
        {filled > 0 && <circle data-arc="value" {...ring} stroke={color} strokeDasharray={`${(ARC * filled) / 100} ${CIRCUMFERENCE}`} />}
      </svg>
      <span className="absolute inset-0 flex items-center justify-center text-[22px] font-light tabular-nums text-fg">
        {percent == null ? 'n/a' : `${Math.round(percent)}%`}
      </span>
    </div>
  )
}
