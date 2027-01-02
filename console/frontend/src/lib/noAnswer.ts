/**
 * What the screen says when a request got no answer, which a planned Console restart causes for a few seconds. The one
 * place for these words. The browser's own text ("Failed to fetch") goes only into a Details a person can copy.
 */
import { QueryClientContext, type Query } from '@tanstack/react-query'
import { useContext } from 'react'

export const NO_ANSWER = 'The Console did not answer.'
export const RESTARTING = 'It may be restarting.'
export const RETRIES = 'This page tries again by itself.'

/** Chrome, Firefox, Safari and Node word a rejected fetch or a cut-off body differently. */
const BROWSER_WORDS = /fetch|network|load failed/i

/**
 * Whether a request failed because nothing answered it. A bare TypeError is not enough: a fault in the page is one too.
 * Status 0 is how ChatRunError says the same.
 */
export function isNoAnswer(error: unknown): boolean {
  if (error instanceof TypeError) return BROWSER_WORDS.test(error.message)
  if (error instanceof DOMException) return error.name === 'TimeoutError'
  return error instanceof Error && (error as { status?: unknown }).status === 0
}

export const rawText = (error: unknown): string => (error instanceof Error ? error.message : String(error))

/** For a read. `retries`: the page asks again on a timer. */
export const readWords = (retries: boolean): string => [NO_ANSWER, RESTARTING, ...(retries ? [RETRIES] : [])].join(' ')

/** After a send with no answer it may or may not have arrived, so this never says it was not sent. */
export const sendWords = (what: string): string => `${NO_ANSWER} ${RESTARTING} It is not known whether ${what} was sent.`

function polls(query: Query): boolean {
  return query.observers.some((observer) => {
    const every = observer.options.refetchInterval
    return Boolean(typeof every === 'function' ? every(query) : every)
  })
}

const polled = new WeakSet<object>()

/**
 * Whether the failed read behind `error` is asked again on a timer, read from its query so that no page can claim it
 * wrongly. Remembered per error: a kept error stays on screen while the query has dropped its own.
 */
export function useRetries(error: unknown): boolean {
  // Outside a query client (a panel drawn on its own) nothing is known to ask again.
  const queries = useContext(QueryClientContext)?.getQueryCache()
  if (typeof error !== 'object' || error === null) return false
  if (!polled.has(error) && queries?.getAll().some((query) => query.state.error === error && polls(query as Query))) polled.add(error)
  return polled.has(error)
}
