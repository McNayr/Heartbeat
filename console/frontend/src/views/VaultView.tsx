/** Browse, search and read the Obsidian vault; writing is in NoteEditor, NewNote and the task cards. The open note and
 * the search live in the URL. */
import { useCallback, useMemo, useState, type FormEvent } from 'react'
import { useSearchParams } from 'react-router'
import { BookOpen } from 'lucide-react'
import { useVaultSearch, useVaultTree } from '../components/vault/api'
import { NewNote } from '../components/vault/NewNote'
import { NoteReader } from '../components/vault/NoteReader'
import { NoteTree } from '../components/vault/NoteTree'
import { BaseList, BasePage } from '../components/vault/live/Live'
import { Freshness } from '../components/page/Freshness'
import { OfflineLine } from '../components/page/OfflineLine'
import { EmptyState, ErrorState, LoadingState } from '../components/ui/EmptyState'
import { useFirstReadError } from '../lib/keptError'
import { useUrlPatch } from '../lib/urlState'

function SearchResults({ query, onOpen, onClear }: { query: string; onOpen: (path: string, heading: string) => void; onClear: () => void }) {
  const search = useVaultSearch(query)
  const paused = search.fetchStatus === 'paused'
  return (
    <section aria-label="Search results" className="space-y-1">
      <button type="button" className="cursor-pointer text-[11.5px] text-accent-strong" onClick={onClear}>
        Back to folders
      </button>
      {search.isError && !search.data && <ErrorState error={search.error} what="the search" />}
      {search.data && <Freshness at={null} failed={search.isError} paused={paused} what="the search" nameWhenOld quiet />}
      {search.isLoading && <LoadingState label="Searching…" />}
      {!search.data && paused && <OfflineLine />}
      {search.data && !search.data.available && <p className="text-[12px] text-fg-3">{search.data.reason ?? 'n/a'}</p>}
      {search.data?.available && !search.data.hits.length && <p className="text-[12px] text-fg-3">{search.isError || paused ? 'Matches unknown.' : 'No matches.'}</p>}
      <ul className="space-y-1">
        {search.data?.hits.map((hit) => (
          <li key={`${hit.path}:${hit.line}`}>
            <button type="button" className="w-full cursor-pointer rounded px-1.5 py-1 text-left hover:bg-tint/[0.04]" onClick={() => onOpen(hit.path, hit.heading)}>
              <span className="block break-words text-[12px] text-fg">{hit.path}</span>
              {hit.heading && <span className="block text-[11px] text-fg-3">{hit.heading}</span>}
              <span className="block break-words text-[11.5px] text-fg-3">{hit.snippet}</span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}

export function VaultView() {
  const tree = useVaultTree()
  const [params] = useSearchParams()
  const patch = useUrlPatch()
  const query = params.get('find')
  const [draft, setDraft] = useState(query ?? '')
  // the same between letters typed in the search, so the open note is not parsed again for each one
  const listed = tree.data?.notes
  const paths = useMemo(() => listed?.map((n) => n.path) ?? [], [listed])
  const open = useCallback((path: string, heading?: string | null) => patch({ note: path, at: heading || null }, { replace: false }), [patch])

  const failed = useFirstReadError(tree)

  // A failed refresh keeps the tree and the open note: the error takes the page only when the tree was never read.
  if (failed) return <div className="p-4"><ErrorState error={failed} what="the vault" /></div>
  if (!tree.data) return <div className="p-4">{tree.fetchStatus === 'paused' ? <OfflineLine /> : <LoadingState label="Loading the vault…" />}</div>
  const paused = tree.fetchStatus === 'paused'
  const notCurrent = tree.isError || paused
  const freshness = <Freshness at={null} failed={tree.isError} paused={paused} what="the vault" nameWhenOld quiet />
  if (!tree.data.available) {
    return (
      <div className="p-4">
        {freshness}
        <EmptyState icon={BookOpen} tone="warn" title="The vault is not available" detail={tree.data.reason ?? 'n/a'} />
      </div>
    )
  }

  const { notes, home, partial } = tree.data
  const current = params.get('note') ?? home
  const submit = (event: FormEvent) => {
    event.preventDefault()
    patch({ find: draft.trim() || null })
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* outside both scrolling columns, so it stays on screen beside notes and search results */}
      <p className="shrink-0 border-b border-line px-3 py-1 text-[12px] text-fg-2">
        Only known key formats and most values written right after a label such as “password:” or “PIN=” are masked. Other passwords are shown as written.
      </p>
      <div className="flex min-h-0 flex-1">
        <aside className="flex w-[280px] shrink-0 flex-col gap-2 overflow-auto border-r border-line p-2">
          {freshness}
          <form onSubmit={submit} role="search">
            <input
              type="search"
              aria-label="Search the vault"
              placeholder="Search the vault"
              maxLength={200}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              className="w-full rounded-md border border-line bg-panel px-2 py-1 text-[12.5px] text-fg placeholder:text-fg-4"
            />
          </form>
          <p className="text-[11px] text-fg-3">Search matches whole words. At most 20 results show.</p>
          <NewNote />
          <BaseList current={current} onOpen={open} />
          {query ? (
            <SearchResults
              query={query}
              onOpen={open}
              onClear={() => {
                setDraft('')
                patch({ find: null })
              }}
            />
          ) : notes.length ? (
            <NoteTree notes={notes} current={current} onOpen={open} />
          ) : (
            <p className="text-[12px] text-fg-3">{partial ? `Notes unknown. ${partial}` : notCurrent ? 'Notes unknown.' : 'The vault has no notes.'}</p>
          )}
        </aside>
        <div className="min-w-0 flex-1 overflow-auto p-4">
          {current?.endsWith('.base') ? (
            <BasePage key={current} path={current} onOpen={open} />
          ) : current ? (
            <NoteReader key={current} path={current} heading={params.get('at')} paths={paths} onOpen={open} />
          ) : (
            <EmptyState icon={BookOpen} title="Pick a note" detail="Choose a note from the list, or search." />
          )}
        </div>
      </div>
    </div>
  )
}
