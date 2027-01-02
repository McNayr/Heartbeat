/** Small pieces the live views share: note links, cell values, "Open in Obsidian", vault images. */
import { useState, type ReactNode } from 'react'
import { ApiError } from '../../../api/client'
import { isNoAnswer } from '../../../lib/noAnswer'
import { imageUrl, obsidianUrl, useAttachment, useViews, type Cell } from './api'

export type Open = (path: string, heading?: string | null) => void

const LINK = 'cursor-pointer text-left text-accent-strong underline decoration-accent/40 underline-offset-2 hover:decoration-accent'

export function Note({ children }: { children: ReactNode }) {
  return <span className="inline-block rounded-md border border-dashed border-line px-2 py-1 text-[11.5px] text-fg-3">{children}</span>
}

/** A link for editing, and for whatever cannot be drawn here. Hidden until the vault's name is known. */
export function OpenInObsidian({ path }: { path: string }) {
  const vault = useViews().data?.vault
  if (!vault) return null
  return (
    <a href={obsidianUrl(vault, path)} className="text-[11.5px] text-accent-strong underline underline-offset-2">
      Open in Obsidian
    </a>
  )
}

/** `noPath`: what to say when `path` is null for another reason than that there is no such note. */
export function PathLink({ path, label, onOpen, noPath = 'No note with this name' }: { path: string | null; label: ReactNode; onOpen: Open; noPath?: string }) {
  const vault = useViews().data?.vault
  if (!path) {
    return (
      <span className="text-fg-3 underline decoration-dashed underline-offset-2" title={noPath}>
        {label}
      </span>
    )
  }
  // the Console opens notes and bases. Obsidian gets only what it shows itself: it may hand another kind of file to
  // the system's default app, and the link's label does not say what is behind it
  if (!/\.(md|base)$/i.test(path)) {
    if (!vault || !/\.(png|jpe?g|gif|webp|bmp|avif|svg|pdf|canvas)$/i.test(path)) {
      return <span title={path}>{label}</span>
    }
    return (
      <a href={obsidianUrl(vault, path)} className={LINK} title={path}>
        {label}
      </a>
    )
  }
  return (
    <button type="button" className={LINK} title={path} onClick={() => onOpen(path)}>
      {label}
    </button>
  )
}

// a component, not a constant element: nothing here may run React while the module is loading
const NA = () => <span className="text-fg-4">n/a</span>

export function Value({ cell, onOpen }: { cell: Cell | undefined; onOpen: Open }): ReactNode {
  if (cell === null || cell === undefined || cell === '') return <NA />
  if (Array.isArray(cell)) {
    if (!cell.length) return <NA />
    return (
      <span className="inline-flex flex-wrap gap-1">
        {cell.map((item, i) => (
          <span key={i} className="rounded border border-line px-1.5">
            <Value cell={item} onOpen={onOpen} />
          </span>
        ))}
      </span>
    )
  }
  if (typeof cell === 'object') {
    if ('error' in cell) return <span className="text-unranked">n/a ({cell.error})</span>
    if ('parts' in cell) {
      return cell.parts.map((part, i) => (typeof part === 'string' ? part : <Value key={i} cell={part} onOpen={onOpen} />))
    }
    return <PathLink path={cell.link} label={cell.label} onOpen={onOpen} />
  }
  return typeof cell === 'boolean' ? (cell ? 'true' : 'false') : String(cell)
}

/** Why an image is not shown. Only the server's own "no such image" says there is none; a 404 without words is no answer. */
function whyNotShown(error: unknown): string {
  if (!error) return 'the image could not be read, is too large, or is of a kind that is not drawn'
  const body = error instanceof ApiError ? (error.body as { error?: unknown; partial?: unknown } | null) : null
  // the server looked, but could not read every folder; its words name them
  if (body?.partial === true && typeof body.error === 'string') return `unknown whether there is an image with this name. ${body.error}`
  const missing = error instanceof ApiError && error.status === 404 && typeof body?.error === 'string'
  return missing
    ? 'no image with this name, or a kind that is not drawn'
    : 'the image lookup could not be read, so it is unknown whether there is an image with this name'
}

/** An image stored in the vault. Nothing is requested until the server says where it is. */
export function VaultImage({ target, from, alt }: { target: string; from: string; alt?: string }) {
  const [name, size] = target.split('|')
  const found = useAttachment(name, from)
  const [broken, setBroken] = useState(false)
  // A picture already found stays through a restart.
  if ((found.isError && !(found.data && isNoAnswer(found.error))) || broken) {
    return (
      <span className="inline-flex flex-wrap items-center gap-2">
        <Note>
          Not shown: {name} ({whyNotShown(found.error)})
        </Note>
        <OpenInObsidian path={from} />
      </span>
    )
  }
  if (!found.data) return <Note>Loading image {name}…</Note>
  const width = /^\d+/.exec(size ?? '')?.[0]
  return (
    <img
      src={imageUrl(found.data.path)}
      alt={alt || name}
      width={width ? Number(width) : undefined}
      className="my-2 max-w-full rounded-md"
      onError={() => setBroken(true)}
    />
  )
}
