/**
 * Draws what /api/obsidian worked out. A view that is not complete says so above its rows, names the missing part and
 * offers Open in Obsidian: a partly filtered list is never shown as the whole one.
 */
import { useState, type ReactNode } from 'react'
import { isNoAnswer, rawText, readWords, useRetries } from '../../../lib/noAnswer'
import { RawDetail } from '../../ui/NoAnswer'
import { Calendar } from './Calendar'
import { Note, OpenInObsidian, PathLink, Value, type Open } from './Parts'
import { TaskChanges, TaskStatusControl, useTaskChanges } from './TaskStatusControl'
import { useBase, useBlock, useViews, type LiveResult, type LiveRow } from './api'

const Check = ({ done }: { done: boolean }) => <input type="checkbox" checked={done} disabled readOnly aria-label={done ? 'done' : 'not done'} />

/** Columns a task row already shows: its title, the facts below, and (as the checklist count) its tasks. */
const ALREADY_SHOWN = new Set(['file.name', 'file.basename', 'title', 'status', 'priority', 'due', 'scheduled', 'projects', 'contexts', 'file.tasks'])

function TaskFacts({ row, data, onOpen }: { row: LiveRow; data: LiveResult; onOpen: Open }) {
  const t = row.task!
  const facts: [string, ReactNode][] = []
  if (t.status) facts.push(['status', t.status])
  if (t.priority) facts.push(['priority', t.priority])
  if (t.due) facts.push(['due', t.due])
  if (t.scheduled) facts.push(['scheduled', t.scheduled])
  for (const key of ['projects', 'contexts'] as const) {
    const value = t[key]
    if (Array.isArray(value) && value.length) facts.push([key, <Value cell={value} onOpen={onOpen} />])
  }
  if (t.checklist) facts.push(['checklist', `${t.checklist[0]}/${t.checklist[1]}`])
  if (t.repeats) facts.push(['repeats', 'yes'])
  data.columns.forEach((c, i) => {
    const cell = row.cells[i]
    if (ALREADY_SHOWN.has(c.id.replace(/^note\./, ''))) return
    if (cell === null || cell === undefined || cell === '' || (Array.isArray(cell) && !cell.length)) return
    facts.push([c.label, <Value cell={cell} onOpen={onOpen} />])
  })
  return (
    <span className="flex flex-wrap gap-x-3 text-[11.5px] text-fg-3">
      {facts.map(([name, value], i) => (
        <span key={i}>
          {name}: <span className="text-fg-2">{value}</span>
        </span>
      ))}
    </span>
  )
}

function TaskCard({ row, data, onOpen }: { row: LiveRow; data: LiveResult; onOpen: Open }) {
  return (
    <div className="flex gap-2">
      <TaskStatusControl path={row.path} title={row.title ?? row.path} done={row.task!.done} />
      <div className="min-w-0">
        <div className={row.task!.done ? 'text-fg-3 line-through' : 'text-fg'}>
          <PathLink path={row.path} label={row.title} onOpen={onOpen} />
        </div>
        <TaskFacts row={row} data={data} onOpen={onOpen} />
      </div>
    </div>
  )
}

function Rows({ data, rows, onOpen }: { data: LiveResult; rows: LiveRow[]; onOpen: Open }) {
  if (data.layout === 'tasks') {
    return (
      <ul className="space-y-1">
        {rows.map((row, i) => (
          <li key={i} className="flex gap-2">
            <Check done={row.task!.done} />
            <span className="min-w-0 flex-1 text-fg-2">
              <Value cell={row.cells[0]} onOpen={onOpen} />
            </span>
            <span className="text-[11px] text-fg-3">
              <PathLink path={row.path} label={row.title} onOpen={onOpen} />
            </span>
          </li>
        ))}
      </ul>
    )
  }
  if (rows[0]?.task && data.layout !== 'table') {
    return (
      <ul className="space-y-1.5">
        {rows.map((row) => (
          <li key={row.path}>
            <TaskCard row={row} data={data} onOpen={onOpen} />
          </li>
        ))}
      </ul>
    )
  }
  if (data.layout === 'table') {
    return (
      <div className="overflow-x-auto">
        <table>
          <thead>
            <tr>
              {data.columns.map((c) => (
                <th key={c.id}>{c.label}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, r) => (
              <tr key={r}>
                {data.columns.map((c, i) => (
                  <td key={c.id}>
                    <Value cell={row.cells[i]} onOpen={onOpen} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    )
  }
  if (data.layout === 'cards') {
    return (
      <div className="grid grid-cols-[repeat(auto-fill,minmax(200px,1fr))] gap-2">
        {rows.map((row, r) => (
          <div key={r} className="rounded-card border border-line bg-panel/60 p-2">
            {data.columns.map((c, i) => (
              <div key={c.id} className="break-words">
                {i > 0 && <span className="mr-1 text-[11px] text-fg-3">{c.label}</span>}
                <Value cell={row.cells[i]} onOpen={onOpen} />
              </div>
            ))}
          </div>
        ))}
      </div>
    )
  }
  return (
    <ul className="space-y-1">
      {rows.map((row, r) => (
        <li key={r}>
          <div className="text-fg">
            <Value cell={row.cells[0]} onOpen={onOpen} />
          </div>
          {data.columns.length > 1 && (
            <div className="flex flex-wrap gap-x-3 text-[11.5px] text-fg-3">
              {data.columns.slice(1).map((c, i) => (
                <span key={c.id}>
                  {c.label}: <Value cell={row.cells[i + 1]} onOpen={onOpen} />
                </span>
              ))}
            </div>
          )}
        </li>
      ))}
    </ul>
  )
}

/** A card can be dragged to another column only when the columns are the statuses. */
function Board({ data, onOpen }: { data: LiveResult; onOpen: Open }) {
  const changes = useTaskChanges()
  const byStatus = data.groups.every((g) => g.rows.every((row) => row.task && row.task.status === g.key))
  return (
    <div className="flex gap-2 overflow-x-auto">
      {data.groups.map((g) => (
        <section
          key={g.key ?? ''}
          aria-label={g.label ?? 'n/a'}
          className="w-[260px] shrink-0 rounded-panel border border-line bg-panel/60 p-2"
          onDragOver={(e) => byStatus && g.key !== null && e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault()
            const path = e.dataTransfer.getData('text/plain')
            if (byStatus && g.key !== null && path) changes?.move(path, g.key)
          }}
        >
          <h4 className="mb-1 font-semibold text-fg-2">
            {g.label ?? 'n/a'} <span className="text-fg-3">{g.rows.length}</span>
          </h4>
          <ul className="space-y-1.5">
            {g.rows.map((row) => (
              <li
                key={row.path}
                className="rounded-card border border-line p-2"
                draggable={byStatus && !!row.task}
                onDragStart={(e) => e.dataTransfer.setData('text/plain', row.path)}
              >
                {row.task ? <TaskCard row={row} data={data} onOpen={onOpen} /> : <Value cell={row.cells[0]} onOpen={onOpen} />}
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  )
}

function Body({ data, onOpen }: { data: LiveResult; onOpen: Open }) {
  if (data.layout === 'unsupported') return null
  if (data.layout === 'calendar') return <Calendar data={data} onOpen={onOpen} />
  if (data.layout === 'kanban') return <Board data={data} onOpen={onOpen} />
  if (!data.groups.some((g) => g.rows.length)) {
    return <p className="text-fg-3">{data.complete ? 'Nothing matches.' : 'No rows to show.'}</p>
  }
  return data.groups.map((g) => (
    <div key={g.key ?? ''} className="space-y-1">
      {(data.groups.length > 1 || g.key !== null) && <h4 className="font-semibold text-fg-2">{g.label ?? 'n/a'}</h4>}
      <Rows data={data} rows={g.rows} onOpen={onOpen} />
    </div>
  ))
}

interface FrameProps {
  kind: string
  query: { data?: LiveResult; isError: boolean; error: unknown }
  open: string
  onView: (view: string) => void
  onOpen: Open
}

function Frame({ kind, query, open, onView, onOpen }: FrameProps) {
  const { data } = query
  const lost = query.isError && isNoAnswer(query.error)
  const retries = useRetries(query.error)
  // A view already drawn stays through a restart; a refusal the server worded still replaces it.
  const failed = query.isError && !(lost && data) ? (lost ? readWords(retries) : rawText(query.error)) : null
  const reason = failed ?? (data && !data.available ? (data.reason ?? 'n/a') : null)
  return (
    <div className="live-block my-2 space-y-2 rounded-panel border border-line px-3 py-2 text-[12.5px]">
      <div className="flex flex-wrap items-center gap-2 text-[11.5px] text-fg-3">
        <span>
          {kind}
          {data?.name ? `: ${data.name}` : ''}
        </span>
        {data && data.views.length > 1 && (
          <select
            aria-label="View"
            value={data.name}
            onChange={(e) => onView(e.target.value)}
            className="rounded border border-line bg-panel px-1 text-fg-2"
          >
            {data.views.map((v) => (
              <option key={v}>{v}</option>
            ))}
          </select>
        )}
        <span className="ml-auto">
          <OpenInObsidian path={open} />
        </span>
      </div>
      <TaskChanges>
        {reason ? (
          <>
            <Note>Not drawn: {reason}</Note>
            {lost && <RawDetail text={rawText(query.error)} />}
          </>
        ) : !data ? (
          <p className="text-fg-3">Loading…</p>
        ) : (
          <>
            {lost && <p className="text-unranked">Not refreshed. {readWords(retries)}</p>}
            {!data.complete && (
              <div role="alert" className="rounded-md border border-unranked/40 px-2 py-1 text-unranked">
                <p className="font-semibold">{data.layout === 'unsupported' ? 'Not drawn' : 'Not complete: rows may be missing'}</p>
                {data.problems.map((p) => (
                  <p key={p}>{p}</p>
                ))}
              </div>
            )}
            {data.complete && data.problems.map((p) => (
              <p key={p} className="text-[11.5px] text-fg-3">
                {p}
              </p>
            ))}
            <Body data={data} onOpen={onOpen} />
          </>
        )}
      </TaskChanges>
    </div>
  )
}

const KINDS: Record<string, string> = { base: 'Bases view', dataview: 'Dataview query', dataviewjs: 'Dataview query', tasks: 'Tasks query' }

/** A ```base, ```dataview, ```dataviewjs or ```tasks block in a note. */
export function LiveBlock({ lang, source, from, onOpen }: { lang: string; source: string; from: string; onOpen: Open }) {
  const [view, setView] = useState<string | null>(null)
  const query = useBlock(from, lang, source, view)
  return <Frame kind={KINDS[lang] ?? 'Block'} query={query} open={from} onView={setView} onOpen={onOpen} />
}

/** A .base file: embedded in a note (`host`), or opened by itself. `target` may be a path or a link target. */
export function LiveBase({ target, view: asked, host, onOpen }: { target: string; view?: string | null; host: string | null; onOpen: Open }) {
  const [view, setView] = useState<string | null>(asked ?? null)
  const query = useBase(target, view, host)
  return <Frame kind="Bases view" query={query} open={query.data?.path ?? target} onView={setView} onOpen={onOpen} />
}

/**
 * The .base files. A view that is not in `files` may still exist when `unread` (the last reading failed or waits
 * offline) or `partial` (the server could not read every folder; the text names them).
 */
function useViewFiles() {
  const { data, isError, errorUpdateCount, fetchStatus } = useViews()
  // React Query drops the error while it asks again for a list it never read; the count stays
  const neverRead = !data && errorUpdateCount > 0
  return {
    files: data?.files ?? [],
    partial: data?.partial ?? null,
    loaded: !!data,
    unread: isError || neverRead || fetchStatus === 'paused' || (!!data && !data.available),
  }
}

/** `[[Some view.base]]` in a note. */
export function BaseLink({ target, onOpen, children }: { target: string; onOpen: Open; children: ReactNode }) {
  const want = target.split('#')[0].trim().toLowerCase()
  const { files, loaded, unread, partial } = useViewFiles()
  const found = files.find((f) => f.path.toLowerCase() === want || f.path.toLowerCase().endsWith(`/${want}`))
  let unknown: string | undefined
  if (unread) unknown = 'Unknown: the list of views could not be read'
  else if (!loaded) unknown = 'Unknown: the list of views has not been read yet'
  else if (partial) unknown = `Unknown: ${partial}`
  return <PathLink path={found?.path ?? null} label={children} onOpen={onOpen} noPath={unknown} />
}

/** The list of .base files, for the Vault's side column. */
export function BaseList({ current, onOpen }: { current: string | null; onOpen: Open }) {
  const { files, unread, partial } = useViewFiles()
  if (!files.length) {
    if (unread) return <p className="text-[12px] text-fg-3">Views unknown: the list of views could not be read.</p>
    return partial ? <p className="text-[12px] text-fg-3">Views unknown. {partial}</p> : null
  }
  return (
    <>
      {unread && <p className="text-[12px] text-fg-3">The list of views could not be refreshed, so some may be missing.</p>}
      {partial && <p className="text-[12px] text-fg-3">Some views may be missing. {partial}</p>}
      <details open={current?.endsWith('.base') || undefined} className="text-[12px]">
        <summary className="cursor-pointer text-fg-2">Views ({files.length})</summary>
        <ul className="mt-1 space-y-0.5">
          {files.map((f) => (
            <li key={f.path}>
              <button
                type="button"
                aria-current={f.path === current ? 'page' : undefined}
                className="w-full cursor-pointer rounded px-1.5 text-left text-fg hover:bg-tint/[0.04] aria-[current=page]:bg-tint/[0.08]"
                title={f.path}
                onClick={() => onOpen(f.path)}
              >
                {f.name}
              </button>
            </li>
          ))}
        </ul>
      </details>
    </>
  )
}

export function BasePage({ path, onOpen }: { path: string; onOpen: Open }) {
  const name = path.slice(path.lastIndexOf('/') + 1).replace(/\.base$/i, '')
  return (
    <article aria-label={name} className="space-y-2">
      <header>
        <h2 className="text-[18px] font-semibold text-fg">{name}</h2>
        <p className="font-mono text-[11px] text-fg-4">{path}</p>
      </header>
      <div className="md">
        <LiveBase target={path} host={null} onOpen={onOpen} />
      </div>
    </article>
  )
}
