/** GET /api/obsidian/* (backend vault_views.py): the vault's live views. Read-only. */
import { useQuery } from '@tanstack/react-query'
import { ApiError, apiBase, fetchRead } from '../../../api/client'

export type Cell = null | string | number | boolean | { link: string | null; label: string } | { parts: Cell[] } | { error: string } | Cell[]

export interface LiveTask {
  done: boolean
  status: string | null
  priority?: string | null
  due?: string | null
  scheduled?: string | null
  contexts?: Cell
  projects?: Cell
  repeats?: boolean
  checklist?: [number, number] | null
}

export interface LiveRow {
  path: string
  cells: Cell[]
  title?: string
  task?: LiveTask
}

export interface LiveEvent {
  date: string
  time: string | null
  kind: string
  path: string
  title: string
  done: boolean
}

export interface LiveResult {
  available: boolean
  reason: string | null
  layout: 'table' | 'list' | 'cards' | 'kanban' | 'calendar' | 'tasks' | 'unsupported'
  name: string
  views: string[]
  columns: { id: string; label: string }[]
  groups: { key: string | null; label: string | null; rows: LiveRow[] }[]
  events: LiveEvent[]
  total: number
  /** false: rows may be missing; `problems` says which part */
  complete: boolean
  problems: string[]
  calendar?: { mode: string; firstDay: number; days: number; overdueOnToday: boolean }
  path?: string
}

export interface VaultViews {
  available: boolean
  reason: string | null
  vault: string | null
  files: { path: string; name: string }[]
  /** which folders could not be read, so more views may exist; null when all were, absent from an older server */
  partial?: string | null
}

async function get<T>(path: string): Promise<T> {
  const res = await fetchRead(apiBase() + path, { headers: { accept: 'application/json' } })
  const body: unknown = await res.json().catch(() => null)
  if (!res.ok || body === null) throw new ApiError(res.status, path, body)
  return body as T
}

const query = (params: Record<string, string | null | undefined>) =>
  new URLSearchParams(Object.entries(params).filter((p): p is [string, string] => p[1] != null)).toString()

export const useViews = () => useQuery({ queryKey: ['vault', 'views'], queryFn: () => get<VaultViews>('/api/obsidian/views') })

/** SHA-256 of a block's source, normalised as the backend does (vault_views._normal): the address says which block,
 * never its text. The lookbehinds keep both patterns linear. */
export async function blockHash(source: string): Promise<string> {
  const normal = source
    .split('\n')
    .map((line) => line.replace(/(?<![ \t\r])[ \t\r]+$/, ''))
    .join('\n')
    .replace(/^\n+|(?<!\n)\n+$/g, '')
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(normal))
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('')
}

export const useBlock = (path: string, lang: string, source: string, view: string | null) =>
  useQuery({
    queryKey: ['vault', 'block', path, lang, source, view],
    queryFn: async () => get<LiveResult>(`/api/obsidian/block?${query({ path, lang, sha256: await blockHash(source), view })}`),
  })

export const useBase = (path: string, view: string | null, host: string | null) =>
  useQuery({
    queryKey: ['vault', 'base', path, view, host],
    queryFn: () => get<LiveResult>(`/api/obsidian/base?${query({ path, view, this: host })}`),
  })

export const useAttachment = (target: string, source: string) =>
  useQuery({
    queryKey: ['vault', 'attachment', target, source],
    queryFn: () => get<{ path: string }>(`/api/obsidian/attachment?${query({ target, source })}`),
  })

export const imageUrl = (path: string) => `${apiBase()}/api/obsidian/image?${query({ path })}`

export const obsidianUrl = (vault: string, path: string) => `obsidian://open?vault=${encodeURIComponent(vault)}&file=${encodeURIComponent(path)}`
