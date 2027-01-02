import { useState } from 'react'
import { ChevronDown, ChevronRight } from 'lucide-react'
import { cn } from '../../lib/cn'
import { useVaultTreePartial, type VaultTree } from './api'

interface Folder {
  folders: Map<string, Folder>
  notes: VaultTree['notes']
}

function build(notes: VaultTree['notes']): Folder {
  const root: Folder = { folders: new Map(), notes: [] }
  for (const note of notes) {
    let at = root
    for (const part of note.path.split('/').slice(0, -1)) {
      let next = at.folders.get(part)
      if (!next) at.folders.set(part, (next = { folders: new Map(), notes: [] }))
      at = next
    }
    at.notes.push(note)
  }
  return root
}

const ROW = 'flex w-full cursor-pointer items-center gap-1 rounded px-1.5 py-0.5 text-left text-[12.5px] hover:bg-tint/[0.04]'

function Level({ folder, prefix, current, onOpen }: { folder: Folder; prefix: string; current: string | null; onOpen: (path: string) => void }) {
  // folders start closed, except the ones leading to the open note; only open ones are rendered
  const [toggled, setToggled] = useState<Record<string, boolean>>({})
  return (
    <ul className={prefix ? 'ml-3 border-l border-line pl-1' : undefined}>
      {[...folder.folders].map(([name, child]) => {
        const path = `${prefix}${name}/`
        const open = toggled[name] ?? current?.startsWith(path) ?? false
        const Chevron = open ? ChevronDown : ChevronRight
        return (
          <li key={path}>
            <button type="button" aria-expanded={open} className={cn(ROW, 'text-fg-2')} onClick={() => setToggled({ ...toggled, [name]: !open })}>
              <Chevron className="size-3 shrink-0 text-fg-4" aria-hidden />
              <span className="truncate">{name}</span>
            </button>
            {open && <Level folder={child} prefix={path} current={current} onOpen={onOpen} />}
          </li>
        )
      })}
      {folder.notes.map((note) => (
        <li key={note.path}>
          <button
            type="button"
            aria-current={note.path === current ? 'page' : undefined}
            className={cn(ROW, 'pl-5', note.path === current ? 'bg-accent-soft text-fg' : 'text-fg-3')}
            onClick={() => onOpen(note.path)}
          >
            <span className="truncate">{note.name}</span>
          </button>
        </li>
      ))}
    </ul>
  )
}

export function NoteTree({ notes, current, onOpen }: { notes: VaultTree['notes']; current: string | null; onOpen: (path: string) => void }) {
  const partial = useVaultTreePartial()
  return (
    <>
      {partial && <p className="text-[12px] text-fg-3">Some notes may be missing. {partial}</p>}
      <nav aria-label="Vault notes">
        <Level folder={build(notes)} prefix="" current={current} onOpen={onOpen} />
      </nav>
    </>
  )
}
