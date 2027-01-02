/** /api/themes (backend themes.py). Fixture mode has no server: the list is empty and nothing can be saved. */
import { ApiError, apiBase, fetchRead, usingFixtures } from '../api/client'
import { isNoAnswer, NO_ANSWER, RESTARTING } from '../lib/noAnswer'
import { isThemeFile, type ThemeFile } from './themeFile'

export interface ThemeListing {
  themes: ThemeFile[]
  problems: Array<{ file: string; error: string }>
}

async function call(path: string, body?: string, method = body === undefined ? 'GET' : 'POST'): Promise<unknown> {
  if (usingFixtures()) {
    if (method === 'GET') return { themes: [], problems: [] }
    throw new Error('Fixture mode: nothing is saved.')
  }
  const res = await (method === 'GET' ? fetchRead : fetch)(`${apiBase()}${path}`, {
    method,
    headers: { accept: 'application/json', ...(body === undefined ? {} : { 'content-type': 'application/json' }) },
    body,
  })
  const answer: unknown = await res.json().catch(() => null)
  if (!res.ok) throw new ApiError(res.status, path, answer)
  return answer
}

/** What to tell the user: the server's own words, and the first contrast failures. */
export function themeError(error: unknown): string {
  if (error instanceof ApiError) {
    const body = error.body as { error?: unknown; failures?: unknown } | null
    if (typeof body?.error === 'string') {
      const failures = Array.isArray(body.failures) ? body.failures.slice(0, 3).join('; ') : ''
      return failures ? `${body.error} (${failures})` : body.error
    }
  }
  // A theme call may be a save or a removal, so this does not say whether it happened.
  if (isNoAnswer(error)) return `${NO_ANSWER} ${RESTARTING}`
  return error instanceof Error ? error.message : String(error)
}

/** How themes.py starts the problem it lists, beside an empty list and status 200, when it cannot read the themes folder. */
const FOLDER_UNREAD = 'cannot read the folder'

/** The server answered, but not with a list that can be used. */
class ListUnread extends Error {}

/** Whether a failed `listThemes` still got an answer, as opposed to none at all (no connection, or the time limit). */
export function serverAnswered(error: unknown): boolean {
  return error instanceof ApiError || error instanceof ListUnread
}

/** What kept the saved file of this theme out of the list, if anything did. A saved theme's file is always `<id>.json`. */
export function problemWith(id: string, problems: ThemeListing['problems']) {
  return problems.find((p) => p.file === `${id}.json`)
}

/** A listed theme that `isThemeFile` refuses, as a problem. */
function notAccepted(theme: unknown): ThemeListing['problems'][number] {
  const id = (theme as { id?: unknown } | null)?.id
  return { file: typeof id === 'string' ? `${id}.json` : 'a theme without an id', error: 'this page does not accept it; reloading the page may help' }
}

/**
 * Throws when the list could not be read, so that it is never taken for an empty one. A theme this page does not
 * accept is listed under `problems`.
 */
export async function listThemes(): Promise<ThemeListing> {
  const answer = (await call('/api/themes')) as Partial<ThemeListing> | null
  if (!Array.isArray(answer?.themes)) throw new ListUnread('The list of saved themes could not be read.')
  const reported = answer.problems ?? []
  const folder = reported.find((p) => p.error.startsWith(FOLDER_UNREAD))
  if (folder) throw new ListUnread(`The list of saved themes could not be read (${folder.error}).`)
  const sent: unknown[] = answer.themes
  return { themes: sent.filter(isThemeFile), problems: [...reported, ...sent.filter((t) => !isThemeFile(t)).map(notAccepted)] }
}

function theme(answer: unknown): ThemeFile {
  const found = (answer as { theme?: unknown } | null)?.theme
  if (!isThemeFile(found)) throw new Error('The server did not answer with a theme.')
  return found
}

/** Sends the file's text as it is; the server validates it and saves it under a free id. */
export async function importTheme(text: string): Promise<ThemeFile> {
  return theme(await call('/api/themes/import', text))
}

/**
 * Deletes a saved theme. Also resolves when the server answers that it has no such theme (one only this browser
 * still has). Anything else throws, a bare 404 included, so the theme is kept. It does not check the saved file
 * first: the caller does, with a list it has just read (see `RemovePanel`).
 */
export async function deleteTheme(id: string): Promise<void> {
  let answer: unknown
  try {
    answer = await call(`/api/themes/${encodeURIComponent(id)}`, undefined, 'DELETE')
  } catch (error) {
    if (error instanceof ApiError && error.status === 404 && (error.body as { reason?: unknown } | null)?.reason === 'not_found') return
    throw error
  }
  if ((answer as { deleted?: unknown } | null)?.deleted !== id) throw new Error('The server did not confirm the removal.')
}

/** Makes a dark and light theme from two colours, then saves it. */
export async function generateTheme(seeds: { name: string; ground: string; accent: string }): Promise<ThemeFile> {
  const made = theme(await call('/api/themes/generate', JSON.stringify(seeds)))
  return importTheme(JSON.stringify(made))
}
