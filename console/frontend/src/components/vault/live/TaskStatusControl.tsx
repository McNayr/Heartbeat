/**
 * The tick box and status menu of a task card, and the notice with Undo. The notice belongs to the view, not the card:
 * a ticked task leaves an open list and takes its card along. Nothing moves until the server has confirmed.
 */
import { useQueryClient } from '@tanstack/react-query'
import { createContext, useCallback, useContext, useRef, useState, type ReactNode } from 'react'
import { OpenInObsidian } from './Parts'
import { TaskRefused, saveTaskStatus, taskKey, undoTaskStatus, useTask, type TaskInfo } from './api'

/** refusals that can pass, so the same Undo may work on another try (vault_write.py REFUSALS) */
const RETRYABLE = new Set(['busy', 'syncing', 'focused', 'obsidian_unknown', 'unreachable', 'timer'])

interface Notice {
  text: string
  undoId?: string | null
  failed?: boolean
}

interface Changes {
  busy: boolean
  change: (path: string, info: TaskInfo, status: string) => void
  /** for a card dropped on a column: the same change, with the version the card shows */
  move: (path: string, status: string) => void
}

const Context = createContext<Changes | null>(null)
export const useTaskChanges = () => useContext(Context)

export function TaskChanges({ children }: { children: ReactNode }) {
  const client = useQueryClient()
  const [notice, setNotice] = useState<Notice | null>(null)
  const [busy, setBusy] = useState(false)
  const running = useRef(false)

  const run = useCallback(
    async (work: () => Promise<Notice>) => {
      if (running.current) return
      running.current = true
      setBusy(true)
      setNotice(null)
      try {
        setNotice(await work())
      } catch (error) {
        setNotice({ text: error instanceof Error ? error.message : 'The change could not be confirmed.', failed: true })
      } finally {
        // also after a refusal: the card may be showing what is no longer so
        await Promise.all(['task', 'block', 'base', 'note'].map((kind) => client.invalidateQueries({ queryKey: ['vault', kind] })))
        running.current = false
        setBusy(false)
      }
    },
    [client],
  )

  const change = useCallback(
    (path: string, info: TaskInfo, status: string) => {
      const { version } = info
      if (!info.writable || !version || status === info.status) return
      const to = info.choices.find((c) => c.value === status)
      if (!to) return
      const wasDone = info.choices.some((c) => c.value === info.status && c.done)
      const text = to.done ? 'Marked done.' : wasDone ? 'Reopened.' : `Moved to ${to.label}.`
      void run(async () => ({ text, undoId: (await saveTaskStatus(path, status, version)).undo_id }))
    },
    [run],
  )

  const move = useCallback(
    (path: string, status: string) => {
      const info = client.getQueryData<TaskInfo>(taskKey(path))
      if (info) change(path, info, status)
    },
    [client, change],
  )

  const undo = (undoId: string) =>
    void run(async () => {
      try {
        await undoTaskStatus(undoId)
      } catch (error) {
        if (error instanceof TaskRefused && RETRYABLE.has(error.reason ?? '')) return { text: error.message, failed: true, undoId }
        throw error
      }
      return { text: 'Undone.' }
    })

  return (
    <Context.Provider value={{ busy, change, move }}>
      {notice && (
        <div role={notice.failed ? 'alert' : 'status'} className="rounded-md border border-line px-2 py-1">
          <p className={notice.failed ? 'text-unranked' : 'text-fg-2'}>
            {notice.text}
            {notice.undoId && (
              <button
                type="button"
                disabled={busy}
                onClick={() => undo(notice.undoId!)}
                className="ml-2 cursor-pointer text-accent-strong underline underline-offset-2 disabled:cursor-not-allowed disabled:opacity-50"
              >
                Undo
              </button>
            )}
          </p>
          {!notice.failed && <p className="text-[11px] text-fg-3">Changed from the Console page. The Console cannot prove who clicked.</p>}
        </div>
      )}
      {children}
    </Context.Provider>
  )
}

/** `done` is what the view says; it stands until the task itself has been read. */
export function TaskStatusControl({ path, title, done }: { path: string; title: string; done: boolean }) {
  const changes = useTaskChanges()
  const { data: info, isError } = useTask(path)
  const current = info?.choices.find((c) => c.value === info.status)

  if (!changes || !info?.writable || !current) {
    const why = isError ? 'The Console could not read whether this task can be changed.' : (info?.message ?? null)
    return (
      <span className="flex flex-col items-start gap-1">
        <input type="checkbox" checked={done} disabled readOnly aria-label={done ? 'done' : 'not done'} title={why ?? undefined} />
        {/* switched off is the same for every card, so it is only said on hover */}
        {why && info?.reason !== 'off' && (
          <span className="text-[11px] text-fg-3">
            {why} <OpenInObsidian path={path} />
          </span>
        )}
      </span>
    )
  }

  const toggled = current.done ? info.default_status : info.choices.find((c) => c.done)?.value
  return (
    <span className="flex flex-col items-start gap-1">
      <input
        type="checkbox"
        checked={current.done}
        disabled={changes.busy || !toggled}
        aria-label={`Done: ${title}`}
        onChange={() => toggled && changes.change(path, info, toggled)}
      />
      <select
        aria-label={`Status of ${title}`}
        value={current.value}
        disabled={changes.busy}
        onChange={(e) => changes.change(path, info, e.target.value)}
        className="rounded border border-line bg-panel px-1 text-[11px] text-fg-2"
      >
        {info.choices.map((c) => (
          <option key={c.value} value={c.value}>
            {c.label}
          </option>
        ))}
      </select>
    </span>
  )
}
