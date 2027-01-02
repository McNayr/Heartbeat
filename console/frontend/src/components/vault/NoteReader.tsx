import { useEffect, useMemo, useRef, type ReactNode } from 'react'
import { Freshness } from '../page/Freshness'
import { ErrorState, LoadingState } from '../ui/EmptyState'
import { isNoAnswer } from '../../lib/noAnswer'
import { useVaultNote, useVaultRelated } from './api'
import { parseWiki, plainHeading, resolveLink } from './links'
import { NoteEditor } from './NoteEditor'
import { NoteLink, NoteMarkdown, type NoteContext } from './NoteMarkdown'
import { KanbanNote } from './live/KanbanNote'
import { OpenInObsidian } from './live/Parts'

/** One frontmatter value as text, with its wikilinks clickable; nothing to show reads "n/a". */
function Value({ value, context }: { value: unknown; context: NoteContext }): ReactNode {
  if (value === null || value === undefined || value === '') return <span className="text-fg-4">n/a</span>
  if (Array.isArray(value)) {
    if (!value.length) return <span className="text-fg-4">n/a</span>
    return (
      <span className="flex flex-wrap gap-1">
        {value.map((item, i) => (
          <span key={i} className="rounded border border-line px-1.5">
            <Value value={item} context={context} />
          </span>
        ))}
      </span>
    )
  }
  if (typeof value === 'object') return <span className="text-fg-4">n/a</span> // nested maps are not parsed
  const text = String(value)
  const parts = text
    .split(/(\[\[[^[\]\n]+\]\])/)
    .map((part, i) => {
      if (!part.startsWith('[[') || !part.endsWith(']]')) return part
      const { target, label, heading } = parseWiki(part.slice(2, -2))
      return (
        <NoteLink key={i} dest={resolveLink(target, context.from, context.paths)} heading={heading} context={context}>
          {label}
        </NoteLink>
      )
    })
  // several lines: a value the server could not parse, shown as written
  return text.includes('\n') ? <span className="block whitespace-pre-wrap">{parts}</span> : parts
}

function Related({ context }: { context: NoteContext }) {
  const related = useVaultRelated(context.from)
  if (!related.data) {
    return <p className="text-[12px] text-fg-3">{related.isError ? 'Related notes: n/a' : 'Loading related notes…'}</p>
  }
  const { available, reason, hits, partial } = related.data
  const paused = related.fetchStatus === 'paused'
  // a refresh that failed or waits offline keeps the last answer: it is shown below the warning, but an empty one no longer says there are none
  const failed = <Freshness at={null} failed={related.isError} paused={paused} what="the related notes" nameWhenOld quiet />
  if (!available || !hits.length) {
    return (
      <div>
        {failed}
        <p className="text-[12px] text-fg-3">
          {!available ? `Related notes: ${reason ?? 'n/a'}` : related.isError || paused ? 'Related notes: unknown.' : 'No related notes.'}
        </p>
      </div>
    )
  }
  return (
    <div>
      {failed}
      <h3 className="mb-1 text-[12px] font-semibold text-fg-2">Related notes</h3>
      {partial && <p className="mb-1 text-[12px] text-fg-3">Some related notes may be missing. {partial}</p>}
      <ul className="space-y-0.5 text-[12.5px]">
        {hits.map((hit) => (
          <li key={hit.path}>
            <NoteLink dest={hit.path} context={context}>
              {hit.path}
            </NoteLink>
          </li>
        ))}
      </ul>
    </div>
  )
}

export function NoteReader({ path, heading, paths, onOpen }: { path: string; heading: string | null; paths: readonly string[]; onOpen: NoteContext['onOpen'] }) {
  const note = useVaultNote(path)
  const article = useRef<HTMLElement>(null)
  const context = useMemo<NoteContext>(() => ({ from: path, paths, onOpen }), [path, paths, onOpen])

  useEffect(() => {
    if (!heading || !note.data) return
    // a search hit names the heading as written; a link may name it as shown
    const wanted = [heading, plainHeading(heading)].map((h) => h.toLowerCase())
    const found = [...(article.current?.querySelectorAll('h1,h2,h3,h4,h5,h6') ?? [])].find((h) =>
      wanted.includes(h.textContent?.trim().toLowerCase() ?? ''),
    )
    found?.scrollIntoView?.({ block: 'start' })
  }, [heading, note.data])

  // A note already read stays through a restart.
  if (note.isError && !(note.data && isNoAnswer(note.error))) return <ErrorState error={note.error} what="the note" />
  if (!note.data) return <LoadingState label="Loading the note…" />

  const { name, body, frontmatter, masked } = note.data
  const properties = Object.entries(frontmatter)
  return (
    <article ref={article} aria-label={name} className="mx-auto max-w-[780px] space-y-3">
      <header>
        {note.isError && <Freshness at={null} failed what="this note" />}
        <h2 className="text-[18px] font-semibold text-fg">{name}</h2>
        <p className="font-mono text-[11px] text-fg-4">{path}</p>
        <OpenInObsidian path={path} />
        <NoteEditor key={path} path={path} />
        {masked > 0 && (
          <p className="text-[12px] text-unranked">
            {masked} {masked === 1 ? 'secret' : 'secrets'} masked
          </p>
        )}
      </header>
      {properties.length > 0 && (
        <section aria-label="Properties" className="rounded-panel border border-line bg-panel/60 px-3 py-2">
          <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-[12px]">
            {properties.map(([key, value]) => (
              <div key={key} className="contents">
                <dt className="text-fg-3">{key}</dt>
                <dd className="min-w-0 break-words text-fg-2">
                  <Value value={value} context={context} />
                </dd>
              </div>
            ))}
          </dl>
        </section>
      )}
      {'kanban-plugin' in frontmatter ? (
        <KanbanNote body={body} render={(text) => <NoteMarkdown source={text} context={context} />} />
      ) : body.trim() ? (
        <NoteMarkdown source={body} context={context} />
      ) : (
        <p className="text-[12.5px] text-fg-3">This note has no text.</p>
      )}
      <footer className="border-t border-line pt-3">
        <Related context={context} />
      </footer>
    </article>
  )
}
