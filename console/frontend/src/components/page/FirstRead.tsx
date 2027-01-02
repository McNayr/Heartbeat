/**
 * What a page shows while its read has given nothing yet: the error, kept while it is asked again; else that the browser
 * is offline; else that it is reading. It words none of these itself: ErrorState and OfflineLine do.
 */
import type { ReactNode } from 'react'
import type { FetchStatus } from '@tanstack/react-query'
import { useFirstReadError } from '../../lib/keptError'
import { ErrorState, LoadingState } from '../ui/EmptyState'
import { OfflineLine } from './OfflineLine'

interface FirstReadProps {
  /** The query. One that can change what it asks for needs a `key`, so that one answer's error is not kept for another. */
  read: { data: unknown; error: Error | null; isFetched: boolean; fetchStatus: FetchStatus }
  /** What failed, as ErrorState takes it. */
  what: string
  /** The loading line. */
  label: string
  /** It takes a whole page, so it is set in from the edges. */
  page?: boolean
  /** Shown in place of the offline line. */
  offline?: ReactNode
  /** Another way to show some errors; undefined leaves one to ErrorState. */
  failure?: (error: Error | string) => ReactNode
}

export function FirstRead({ read, what, label, page = false, offline, failure }: FirstReadProps) {
  const failed = useFirstReadError(read)
  if (read.data != null) return null
  const inset = page ? 'p-6' : undefined
  if (failed) return failure?.(failed) ?? <ErrorState error={failed} what={what} className={page ? 'm-6' : undefined} />
  if (read.fetchStatus === 'paused') return offline ?? <OfflineLine className={inset} />
  return <LoadingState label={label} className={inset} />
}
