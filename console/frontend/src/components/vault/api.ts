/** GET /api/vault/* (backend vault.py). Read-only: there is nothing here that writes. */
import { useQuery } from '@tanstack/react-query'
import { ApiError, apiBase, fetchRead } from '../../api/client'

interface Listing {
  available: boolean
  reason: string | null
  /** which folders could not be read, so more may exist; null when all were, absent from an older server */
  partial?: string | null
}

export interface VaultTree extends Listing {
  notes: { path: string; name: string }[]
  home: string | null
}

export interface VaultNote {
  path: string
  name: string
  frontmatter: Record<string, unknown>
  body: string
  masked: number
}

export interface VaultSearch extends Listing {
  hits: { path: string; heading: string; line: number; snippet: string }[]
}

export interface VaultRelated extends Listing {
  hits: { path: string; score: number }[]
}

async function get<T>(path: string, read: typeof fetchRead = fetchRead): Promise<T> {
  const res = await read(apiBase() + path, { headers: { accept: 'application/json' } })
  const body: unknown = await res.json().catch(() => null)
  if (!res.ok || body === null) throw new ApiError(res.status, path, body)
  return body as T
}

const q = encodeURIComponent

/*
 * A list that misses a folder must not read as empty. The page prints "no notes" or "No matches." for an empty list that
 * is available, and `reason` for one that is not, so a partial list is handed on as not available, with the sentence as
 * its reason. The page shows a search's hits below its reason either way.
 */
const unknownTree = (tree: VaultTree): VaultTree =>
  tree.partial && !tree.notes.length ? { ...tree, available: false, reason: `Notes unknown. ${tree.partial}` } : tree

const partialSearch = (found: VaultSearch): VaultSearch =>
  found.partial
    ? { ...found, available: false, reason: `${found.hits.length ? 'Some matches may be missing.' : 'Matches unknown.'} ${found.partial}` }
    : found

const unknownRelated = (found: VaultRelated): VaultRelated =>
  found.partial && !found.hits.length ? { ...found, available: false, reason: `unknown. ${found.partial}` } : found

const treeQuery = { queryKey: ['vault', 'tree'], queryFn: () => get<VaultTree>('/api/vault/tree') }

export const useVaultTree = () => useQuery({ ...treeQuery, select: unknownTree })

const partialOf = (tree: VaultTree) => tree.partial ?? null

/** Which folders the tree on screen misses, null for none. It follows `useVaultTree`'s reading and never asks itself. */
export const useVaultTreePartial = () => useQuery({ ...treeQuery, select: partialOf, enabled: false }).data ?? null

export const useVaultNote = (path: string | null) =>
  useQuery({
    queryKey: ['vault', 'note', path],
    queryFn: () => get<VaultNote>(`/api/vault/note?path=${q(path!)}`),
    enabled: path !== null,
  })

export const useVaultSearch = (query: string | null) =>
  useQuery({
    queryKey: ['vault', 'search', query],
    // no time limit: a search reads every note, which may rightly take long after a restart
    queryFn: () => get<VaultSearch>(`/api/vault/search?q=${q(query!)}`, fetch),
    enabled: query !== null,
    select: partialSearch,
    refetchOnWindowFocus: false, // a search reads every note: coming back to the window must not run it again
  })

export const useVaultRelated = (path: string) =>
  useQuery({
    queryKey: ['vault', 'related', path],
    queryFn: () => get<VaultRelated>(`/api/vault/related?path=${q(path)}`),
    select: unknownRelated,
  })
