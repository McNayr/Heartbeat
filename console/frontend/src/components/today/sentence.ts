/** The one large sentence on Today, built only from what was read. */
export interface Facts {
  /** Approvals and escalations found; null = could not check. */
  needs: number | null
  /** A source of needs failed, so there may be more than were found. */
  incomplete: boolean
  /** Questions, today's work and progress were all read. */
  rest: boolean
  working: number | null
  /** Open questions; null = could not read. They can wait, but with any open it is not "All quiet". */
  questions: number | null
  /** Changes that went live today; null = could not read. Left out = not said here. */
  fresh?: number | null
  /** Services and the self-check are all known to be fine. */
  healthy: boolean
  stale: boolean
}

export const workingWords = (n: number) => (n === 0 ? 'nobody is working' : n === 1 ? '1 person is working' : `${n} people are working`)
const freshWords = (n: number) => (n === 0 ? 'nothing new went live today' : n === 1 ? '1 change went live today' : `${n} changes went live today`)
const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)

export function headline({ needs, incomplete, rest, working, questions, fresh, healthy, stale }: Facts): string {
  const unchecked = needs == null || (needs === 0 && incomplete)
  const allRead = working != null && fresh !== null && rest
  const parts: string[] = []
  if (unchecked) parts.push('Could not check what needs you.')
  else if (needs) {
    parts.push(needs === 1 ? '1 thing needs you.' : `${needs} things need you.`)
    if (incomplete) parts.push('Could not check everything.')
  } else if (allRead && healthy && !stale) parts.push(questions ? 'Nothing urgent needs you.' : 'All quiet.')
  else parts.push(stale ? 'Nothing needed you at the last reading.' : 'Nothing needs you.')

  if (!needs) {
    const known = [working != null && workingWords(working), fresh != null && freshWords(fresh)].filter(Boolean)
    if (known.length) parts.push(`${capital(known.join(' and '))}.`)
  }
  const unknown = [working == null && 'who is working', fresh === null && 'what is new today'].filter(Boolean)
  if (unknown.length) parts.push(`Could not read ${unknown.join(' or ')}.`)
  if (!unchecked && needs === 0 && !healthy) parts.push('See the note at the bottom.')
  if (stale) parts.push('This may be out of date.')
  return parts.join(' ')
}
