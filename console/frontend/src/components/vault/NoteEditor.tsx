/**
 * Edit the text of the open note: GET /api/vault/note/edit and POST /api/vault/note/save (backend vault_note_write.py).
 * A draft keeps the version it was started on, so a note changed meanwhile comes back as a conflict that shows both.
 * When nothing can be written, one line says why.
 */
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { ApiError, apiBase, fetchRead } from '../../api/client'

export interface EditInfo {
  writable: boolean
  reason: string | null
  message: string | null
  text: string | null
  version: string | null
  /** a save goes to the project's own file, and the vault sync brings it here */
  in_project: boolean
}

interface Conflict {
  message: string
  /** what the note holds now */
  current: string
  version: string
}

interface Draft {
  text: string
  /** the note's text and version this draft is an edit of */
  base: string
  version: string
  conflict: Conflict | null
}

const UNCONFIRMED = 'The save could not be confirmed. Open the note and check it.'
const REFUSED = 'The Console refused this save and did not say why. Nothing was saved.'
const NO_ANSWER = 'Editing: n/a (the Console did not say whether this note can be changed).'
const BUTTON = 'cursor-pointer rounded-md border px-3 py-1 text-[12.5px] text-fg hover:bg-tint/[0.06] disabled:cursor-default disabled:opacity-50'
const BOX = 'w-full rounded-md border border-line bg-panel px-2 py-1 font-mono text-[12.5px] text-fg'

/** Unsaved text by note, so that following a link does not lose it. In this tab's memory only. */
const drafts = new Map<string, Draft>()

const editKey = (path: string) => ['vault', 'edit', path]

async function readForEdit(path: string): Promise<EditInfo> {
  const url = `/api/vault/note/edit?path=${encodeURIComponent(path)}`
  const res = await fetchRead(apiBase() + url, { headers: { accept: 'application/json' } })
  const body = (await res.json().catch(() => null)) as EditInfo | null
  if (!res.ok || typeof body?.writable !== 'boolean') throw new ApiError(res.status, url, body)
  return body
}

class NoteConflict extends Error {
  conflict: Conflict
  constructor(conflict: Conflict) {
    super(conflict.message)
    this.conflict = conflict
  }
}

/** Throws an Error whose message may be shown. Never retried by itself. */
async function saveNote(path: string, text: string, version: string): Promise<{ inProject: boolean }> {
  let res: Response
  let body: { ok?: boolean; in_project?: boolean; message?: string; current?: string; version?: string } | null
  try {
    res = await fetch(`${apiBase()}/api/vault/note/save`, {
      method: 'POST',
      headers: { accept: 'application/json', 'content-type': 'application/json' },
      body: JSON.stringify({ path, text, version }),
    })
    body = await res.json()
  } catch {
    throw new Error(UNCONFIRMED)
  }
  // the server knows who it refused: another page, an agent's browser, a program it could not trace
  if (res.status === 403) throw new Error(body?.message || REFUSED)
  if (res.status === 409 && typeof body?.current === 'string' && body.version) {
    throw new NoteConflict({ message: body.message ?? 'This note changed since you started.', current: body.current, version: body.version })
  }
  if (!res.ok || body?.ok !== true) throw new Error(body?.message ?? UNCONFIRMED)
  return { inProject: body.in_project === true }
}

export function NoteEditor({ path }: { path: string }) {
  const client = useQueryClient()
  const info = useQuery({ queryKey: editKey(path), queryFn: () => readForEdit(path) })
  const [draft, setDraft] = useState<Draft | null>(() => drafts.get(path) ?? null)
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<{ text: string; failed: boolean } | null>(null)
  /** "Keep what is in the note" was clicked, and the operator has not yet said that their own text may go */
  const [asking, setAsking] = useState(false)
  const unsaved = draft !== null && draft.text !== draft.base

  const keep = (next: Draft | null) => {
    if (next) drafts.set(path, next)
    else drafts.delete(path)
    setDraft(next)
  }

  useEffect(() => {
    if (!unsaved) return
    const warn = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [unsaved])

  // read again on the click: what the page holds may be older than the note
  const start = async () => {
    setBusy(true)
    setResult(null)
    try {
      const fresh = await readForEdit(path)
      client.setQueryData(editKey(path), fresh)
      if (fresh.writable && fresh.text !== null && fresh.version) {
        keep({ text: fresh.text, base: fresh.text, version: fresh.version, conflict: null })
      }
    } catch {
      setResult({ text: 'The note could not be opened for editing. Try again.', failed: true })
    } finally {
      setBusy(false)
    }
  }

  const save = async (from: Draft, version: string) => {
    setBusy(true)
    setResult(null)
    try {
      const { inProject } = await saveNote(path, from.text, version)
      keep(null)
      setResult({
        text: `${inProject ? "Saved in the project's own file. This page shows it once the vault sync has run." : 'Saved in the vault.'} The Console cannot prove who clicked.`,
        failed: false,
      })
    } catch (error) {
      if (error instanceof NoteConflict) keep({ ...from, conflict: error.conflict })
      else setResult({ text: error instanceof Error ? error.message : UNCONFIRMED, failed: true })
    } finally {
      for (const kind of ['note', 'edit', 'block', 'base', 'task']) void client.invalidateQueries({ queryKey: ['vault', kind] })
      setBusy(false)
    }
  }

  const conflict = draft?.conflict ?? null
  return (
    <div className="mt-1 space-y-2">
      {!draft && info.data?.writable && (
        <button type="button" disabled={busy} onClick={() => void start()} className={`${BUTTON} border-line`}>
          Edit
        </button>
      )}
      {!draft && info.data && !info.data.writable && <p className="text-[12px] text-fg-3">{info.data.message ?? NO_ANSWER}</p>}
      {!draft && !info.data && info.isError && <p className="text-[12px] text-fg-3">{NO_ANSWER}</p>}
      {draft && (
        <section aria-label="Edit this note" className="space-y-2 rounded-panel border border-line p-2.5">
          {conflict && (
            <div role="alert" className="space-y-1 text-[12.5px] text-fg-2">
              <p className="text-unranked">{conflict.message} Both versions are below.</p>
              <h3 className="font-semibold text-fg">In the note now</h3>
              <pre aria-label="In the note now" className="max-h-[40vh] overflow-auto rounded-md border border-line px-2 py-1 font-mono text-[12.5px] break-words whitespace-pre-wrap">
                {conflict.current}
              </pre>
              <h3 className="font-semibold text-fg">Yours</h3>
            </div>
          )}
          <textarea
            aria-label="Your text"
            rows={18}
            spellCheck={false}
            value={draft.text}
            disabled={busy}
            onChange={(e) => {
              setResult(null)
              setAsking(false)
              keep({ ...draft, text: e.target.value })
            }}
            className={BOX}
          />
          {conflict && asking && (
            <p role="status" className="text-[12.5px] text-unranked">
              Your text is not saved anywhere else. Discard it and keep the note as it is?
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            {conflict && asking ? (
              <>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    setResult(null)
                    setAsking(false)
                    keep(null)
                  }}
                  className={`${BUTTON} border-line`}
                >
                  Discard my text
                </button>
                <button type="button" disabled={busy} onClick={() => setAsking(false)} className={`${BUTTON} border-accent/60`}>
                  Go back to my text
                </button>
              </>
            ) : conflict ? (
              <>
                <button type="button" disabled={busy} onClick={() => void save(draft, conflict.version)} className={`${BUTTON} border-accent/60`}>
                  Replace the note with mine
                </button>
                <button type="button" disabled={busy} onClick={() => setAsking(true)} className={`${BUTTON} border-line`}>
                  Keep what is in the note
                </button>
              </>
            ) : (
              <>
                <button type="button" disabled={busy || !unsaved} onClick={() => void save(draft, draft.version)} className={`${BUTTON} border-accent/60`}>
                  Save
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    setResult(null)
                    keep(null)
                  }}
                  className={`${BUTTON} border-line`}
                >
                  {unsaved ? 'Discard my changes' : 'Close'}
                </button>
              </>
            )}
          </div>
        </section>
      )}
      {result && (
        <p role={result.failed ? 'alert' : 'status'} className={`text-[12.5px] ${result.failed ? 'text-unranked' : 'text-fg-2'}`}>
          {result.text}
        </p>
      )}
    </div>
  )
}
