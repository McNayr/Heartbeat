import { TriangleAlert } from 'lucide-react'
import { cn } from '../../lib/cn'

/** Amber note of what the server could not read, so a short board never passes for the whole one. */
export function ReadErrors({ errors, className }: { errors?: string[]; className?: string }) {
  if (!errors?.length) return null
  return (
    <div
      role="status"
      aria-label="The list may be incomplete"
      className={cn('max-h-32 shrink-0 overflow-y-auto rounded-panel border border-unranked/50 bg-unranked/10 px-3 py-2 text-[12px] text-unranked', className)}
    >
      <p className="flex items-center gap-1.5 font-semibold">
        <TriangleAlert className="size-3.5 shrink-0" aria-hidden />
        The list may be incomplete
      </p>
      <ul className="mt-1 space-y-0.5 break-words">
        {errors.map((note, i) => (
          <li key={i}>{note}</li>
        ))}
      </ul>
    </div>
  )
}
