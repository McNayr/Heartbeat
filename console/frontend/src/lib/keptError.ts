/**
 * A read that has never succeeded and has failed keeps its error on screen. Asking again clears the query's own error,
 * so the last one is kept here.
 */
import { useState } from 'react'

const NO_WORDS = 'No error message is available.'

/**
 * The error to show, or null while there is something to show or no read has finished. A page opened while a failed read
 * is asked again never saw the error, so it gets words saying so.
 */
export function useFirstReadError({ data, error, isFetched }: { data: unknown; error: Error | null; isFetched: boolean }): Error | string | null {
  const [kept, setKept] = useState(error)
  if (error && error !== kept) setKept(error)
  if (data != null || !isFetched) return null
  return error ?? kept ?? NO_WORDS
}
