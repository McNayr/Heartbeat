import { cn } from '../../lib/cn'

/** For a first read that waits for the connection: offline, nothing is asked, so nothing is loading. */
export function OfflineLine({ className }: { className?: string }) {
  return (
    <p role="status" className={cn('text-[12.5px] text-attention', className)}>
      Not read yet: this browser is offline.
    </p>
  )
}
