/**
 * What of a project is unknown, from the portfolio's `errors` ("<what>: <reason>"). One place, so the drawer, the map
 * and the palette agree (the Projects card makes the same checks itself). PROJECTS.md holds the status, AUTONOMY.md the
 * level, the brief the texts: unread, none of them has a default.
 */
import type { Project } from '../api/types'
import { projectTone, type Tone } from './status'

const errorFor = (errors: string[], what: string) => errors.find((e) => e.startsWith(`${what}:`))

/** Why no project's status or priority is known, if PROJECTS.md could not be read. */
export const registryUnread = (errors: string[] = []) => errorFor(errors, 'PROJECTS.md')

/** Why no autonomy level can be drawn, if AUTONOMY.md could not be read. */
export const autonomyUnread = (errors: string[] = []) => errorFor(errors, 'AUTONOMY.md')

export const statusUnknownTone: Tone = { ...projectTone.unranked, label: 'status unknown' }

/** Each is the error that makes it unknown, or undefined when it was read. */
export function projectUnread(project: Project, errors: string[] = []) {
  const registry = registryUnread(errors)
  const brief = errorFor(errors, `projects/${project.brief_path.split('/').pop()}`)
  // The level is listed under the name the brief gives, so an unread brief leaves it unknown too.
  const autonomy = project.autonomy_level == null ? (errorFor(errors, 'AUTONOMY.md') ?? brief) : undefined
  // The brief can name the home; PROJECTS.md does when the brief does not.
  const folder = brief ?? (project.home ? undefined : registry)
  // A home found without the brief is PROJECTS.md's, under a stand-in name: it (and its git) may not be the project's.
  const unconfirmed = !!brief && !!project.home
  return { registry, autonomy, brief, folder, unconfirmed }
}

export type ProjectUnread = ReturnType<typeof projectUnread>
