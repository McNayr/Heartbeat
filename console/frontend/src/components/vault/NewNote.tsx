/**
 * Create a note: GET and POST /api/vault/note/new, and POST /api/vault/note/new/undo (backend vault_note_new.py).
 * A note that is there is never overwritten, and Undo removes the new one only while it is unchanged; the server sees to
 * both. When nothing can be written, one line says why.
 */
import { useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useSyncExternalStore, type FormEvent } from 'react'
import { useSearchParams } from 'react-router'
import { ApiError, apiBase, fetchRead } from '../../api/client'
import { useUrlPatch } from '../../lib/urlState'

interface NewInfo {
  writable: boolean
  reason: string | null
  message: string | null
}

interface Made {
  path: string
  /** null when it cannot be undone from here */
  undoId: string | null
  inProject: boolean
}

interface Kept {
  draft: { path: string; text: string } | null
  made: Made | null
  /** what was sent and is not answered yet; nothing else can be sent or typed until then */
  waiting: 'create' | 'undo' | null
  /** how the last create or undo ended, when there is more to say than `made` does */
  result: { text: string; failed: boolean } | null
}

const NOTHING: Kept = { draft: null, made: null, waiting: null, result: null }
const UNCONFIRMED = 'The Console could not confirm this. Look for the note before trying again.'
const NO_ANSWER = 'New note: n/a (the Console did not say whether one can be created).'
const BUTTON = 'cursor-pointer rounded-md border px-3 py-1 text-[12.5px] text-fg hover:bg-tint/[0.06] disabled:cursor-default disabled:opacity-50'
const FIELD = 'w-full rounded-md border border-line bg-panel px-2 py-1 text-[12.5px] text-fg'

/** The unsaved note, the last creation and what is under way, so that leaving the page loses none of them and an answer
 * that comes after a return shows on the page as it is then. In this tab's memory only. */
const kept = new WeakMap<QueryClient, Kept>()
const listeners = new Set<() => void>()

const read = (client: QueryClient): Kept => kept.get(client) ?? NOTHING

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => void listeners.delete(listener)
}

async function readInfo(): Promise<NewInfo> {
  const url = '/api/vault/note/new'
  const res = await fetchRead(apiBase() + url, { headers: { accept: 'application/json' } })
  const body = (await res.json().catch(() => null)) as NewInfo | null
  if (!res.ok || typeof body?.writable !== 'boolean') throw new ApiError(res.status, url, body)
  return body
}

/** Throws an Error whose message may be shown. Never retried by itself. */
async function send(url: string, sent: object): Promise<{ path: string; in_project?: boolean; undo_id?: string | null }> {
  let res: Response
  let body: { ok?: boolean; path?: string; in_project?: boolean; undo_id?: string | null; message?: string } | null
  try {
    res = await fetch(apiBase() + url, {
      method: 'POST',
      headers: { accept: 'application/json', 'content-type': 'application/json' },
      body: JSON.stringify(sent),
    })
    body = await res.json()
  } catch {
    throw new Error(UNCONFIRMED)
  }
  if (res.status === 403) throw new Error(body?.message ?? 'The Console refused this: only its own page can create a note.')
  if (!res.ok || body?.ok !== true || !body.path) throw new Error(body?.message ?? UNCONFIRMED)
  return { ...body, path: body.path }
}

export function NewNote() {
  const client = useQueryClient()
  const info = useQuery({ queryKey: ['vault', 'new'], queryFn: readInfo })
  const [params] = useSearchParams()
  const patch = useUrlPatch()
  const { draft, made, waiting, result } = useSyncExternalStore(subscribe, () => read(client))
  const busy = waiting !== null
  const unsaved = !!draft?.text
  // an answer that comes after the operator left the page must not change the address, which would bring them back
  const mounted = useRef(true)
  useEffect(() => {
    mounted.current = true
    return () => void (mounted.current = false)
  }, [])

  const keep = (change: Partial<Kept>) => {
    kept.set(client, { ...read(client), ...change })
    for (const listener of listeners) listener()
  }

  useEffect(() => {
    if (!unsaved) return
    const warn = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [unsaved])

  const refresh = () => {
    for (const kind of ['tree', 'note', 'edit', 'block', 'base', 'task']) void client.invalidateQueries({ queryKey: ['vault', kind] })
  }

  const begin = () => {
    const open = params.get('note') ?? ''
    keep({ result: null, draft: { path: open.slice(0, open.lastIndexOf('/') + 1), text: '' } })
  }

  const create = async (event: FormEvent) => {
    event.preventDefault()
    if (!draft) return
    const named = draft.path.trim()
    const path = named.endsWith('.md') ? named : `${named}.md`
    keep({ waiting: 'create', result: null })
    try {
      const done = await send('/api/vault/note/new', { path, text: draft.text })
      const inProject = done.in_project === true
      keep({ draft: null, made: { path, inProject, undoId: done.undo_id ?? null } })
      // a project's note is not in the vault yet, so there is nothing to open
      if (!inProject && mounted.current) patch({ note: path, at: null }, { replace: false })
    } catch (error) {
      keep({ result: { text: error instanceof Error ? error.message : UNCONFIRMED, failed: true } })
    } finally {
      refresh()
      keep({ waiting: null })
    }
  }

  const undo = async (from: Made) => {
    keep({ waiting: 'undo', result: null })
    try {
      await send('/api/vault/note/new/undo', { undo_id: from.undoId })
      keep({
        made: null,
        result: {
          text: from.inProject
            ? `Removed ${from.path} from the project's own folder. The vault's copy can stay listed here until the vault sync has run.`
            : `Removed ${from.path}.`,
          failed: false,
        },
      })
      if (mounted.current && params.get('note') === from.path) patch({ note: null, at: null })
    } catch (error) {
      keep({ result: { text: error instanceof Error ? error.message : UNCONFIRMED, failed: true } })
    } finally {
      refresh()
      keep({ waiting: null })
    }
  }

  return (
    <div className="space-y-1.5">
      {!draft && info.data?.writable && (
        <button type="button" disabled={busy} onClick={begin} className={`${BUTTON} border-line`}>
          New note
        </button>
      )}
      {info.data && !info.data.writable && <p className="text-[11px] text-fg-3">{info.data.message ?? NO_ANSWER}</p>}
      {!info.data && info.isError && <p className="text-[11px] text-fg-3">{NO_ANSWER}</p>}
      {draft && (
        <form aria-label="New note" onSubmit={(e) => void create(e)} className="space-y-1.5 rounded-panel border border-line p-2">
          <label className="block text-[11.5px] text-fg-2">
            Folder and name
            <input
              type="text"
              maxLength={997}
              spellCheck={false}
              value={draft.path}
              disabled={busy}
              onChange={(e) => keep({ draft: { ...draft, path: e.target.value } })}
              className={FIELD}
            />
          </label>
          <label className="block text-[11.5px] text-fg-2">
            Text
            <textarea
              rows={10}
              spellCheck={false}
              value={draft.text}
              disabled={busy}
              onChange={(e) => keep({ draft: { ...draft, text: e.target.value } })}
              className={`${FIELD} font-mono`}
            />
          </label>
          <p className="text-[11px] text-fg-3">The folder must be there already. A note that exists is never overwritten.</p>
          <div className="flex flex-wrap gap-2">
            <button
              type="submit"
              disabled={busy || !info.data?.writable || !draft.text.trim() || !draft.path.trim() || draft.path.trim().endsWith('/')}
              className={`${BUTTON} border-accent/60`}
            >
              Create
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => keep({ draft: null, result: null })}
              className={`${BUTTON} border-line`}
            >
              {unsaved ? 'Discard this note' : 'Close'}
            </button>
          </div>
        </form>
      )}
      {made && (
        <div className="space-y-1 text-[12px] text-fg-2">
          <p role="status" className="break-words">
            {made.inProject
              ? `Created ${made.path} in the project's own folder. This page shows it once the vault sync has run.`
              : `Created ${made.path} in the vault.`}{' '}
            The Console cannot prove who clicked.
          </p>
          {made.undoId ? (
            <>
              <button type="button" disabled={busy} onClick={() => void undo(made)} className={`${BUTTON} border-line`}>
                Undo creating it
              </button>
              <p className="text-[11px] text-fg-3">
                {made.inProject ? 'Undo works only while the note is unchanged.' : 'Undo works only while the note is unchanged and Obsidian is closed.'}
              </p>
            </>
          ) : (
            <p className="text-[11px] text-fg-3">Undo: n/a (no record of this creation could be kept).</p>
          )}
        </div>
      )}
      {waiting && (
        <p className="text-[12px] text-fg-2">
          {waiting === 'create'
            ? 'Creating this note. The Console has not answered yet, so it may be there already.'
            : 'Undoing this. The Console has not answered yet, so the note may be gone already.'}
        </p>
      )}
      {result && (
        <p role={result.failed ? 'alert' : 'status'} className={`text-[12px] break-words ${result.failed ? 'text-unranked' : 'text-fg-2'}`}>
          {result.text}
        </p>
      )}
    </div>
  )
}
