/**
 * Ctrl/⌘K: jump to a page, project, person, job, card, agent or chat. It reads the same queries the views use (nothing
 * is fetched while it is closed) and stays on the keyboard: type, arrows, Enter, Escape.
 */
import { startTransition, useEffect, useMemo, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from 'react'
import { useNavigate } from 'react-router'
import { useAgents, useBoard, useOffice, usePortfolio } from '../../api/queries'
import { cn } from '../../lib/cn'
import { buildItems, OLD_PAGES, UNLISTED_PAGES, type PaletteItem, type PaletteKind } from '../../lib/paletteItems'
import { loadUsage, rank, recordUse } from '../../lib/paletteRank'
import { registryUnread } from '../../lib/projectUnread'
import { useUi } from '../../state/ui'
import { useChatSessions, useChatState } from '../chat/chatState'
import { NAV_ITEMS } from '../shell/LeftRail'

const SHOWN = 50

const KIND_LABEL: Record<PaletteKind, string> = {
  page: 'Page',
  project: 'Project',
  staff: 'Staff',
  job: 'Job',
  card: 'Card',
  agent: 'Agent',
  chat: 'Chat',
}

const isShortcut = (e: KeyboardEvent) => (e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'k'

export function CommandPalette() {
  const [open, setOpen] = useState(false)

  useEffect(() => {
    // Capture phase: these keys are the palette's before any view or field sees them.
    const onKey = (e: KeyboardEvent) => {
      const shortcut = isShortcut(e)
      if (!shortcut && !(open && e.key === 'Escape' && !e.isComposing)) return
      e.preventDefault()
      e.stopPropagation()
      if (!e.repeat) setOpen(shortcut && !open)
    }
    window.addEventListener('keydown', onKey, true)
    return () => window.removeEventListener('keydown', onKey, true)
  }, [open])

  return open ? <PaletteDialog onClose={() => setOpen(false)} /> : null
}

interface Source {
  what: string
  loading: boolean
  down: boolean
}

function PaletteDialog({ onClose }: { onClose: () => void }) {
  const navigate = useNavigate()
  const { setSearch } = useUi()
  const { openChat } = useChatState()
  const portfolio = usePortfolio()
  const office = useOffice()
  const board = useBoard()
  const agents = useAgents()
  const chats = useChatSessions()

  const [query, setQuery] = useState('')
  // The highlighted row by id, so a poll that reorders the list does not move the highlight; null = the best one.
  const [activeId, setActiveId] = useState<string | null>(null)
  const [usage] = useState(loadUsage)
  const inputRef = useRef<HTMLInputElement>(null)
  const restoreFocus = useRef(true)

  useEffect(() => {
    const before = document.activeElement
    inputRef.current?.focus()
    return () => {
      if (restoreFocus.current && before instanceof HTMLElement && before.isConnected) before.focus()
    }
  }, [])

  const items = useMemo(
    () => buildItems({ pages: [...NAV_ITEMS, ...OLD_PAGES, ...UNLISTED_PAGES], portfolio: portfolio.data, office: office.data, board: board.data, agents: agents.data, chats: chats.data }),
    [portfolio.data, office.data, board.data, agents.data, chats.data],
  )
  const ranked = useMemo(() => rank(items, query, usage), [items, query, usage])
  const results = ranked.slice(0, SHOWN)
  const found = results.findIndex((r) => r.id === activeId)
  const active = found < 0 ? 0 : found

  useEffect(() => {
    document.getElementById(`hb-palette-option-${active}`)?.scrollIntoView?.({ block: 'nearest' })
  }, [active])

  const source = (what: string, q: { data: unknown; isError: boolean }): Source => ({ what, loading: !q.data && !q.isError, down: !q.data && q.isError })
  const sources: Source[] = [
    source('projects', portfolio),
    source('staff and jobs', office),
    source('board cards', board),
    source('agents', agents),
    source('chats', chats),
  ]
  const a = agents.data
  const blocks: [string, { available: boolean }][] = a
    ? [['Herdr', a.herdr], ['Hermes', a.hermes], ['Claude Code', a.claude_code], ['Codex', a.codex], ['Antigravity', a.antigravity]]
    : []
  const loading = sources.filter((s) => s.loading).map((s) => s.what)
  const down = [
    ...sources.filter((s) => s.down).map((s) => s.what),
    ...(board.data && !board.data.available ? ['board cards'] : []),
    ...(portfolio.data?.available === false ? ['projects'] : []),
    ...blocks.filter(([, block]) => !block.available).map(([name]) => `${name} agents`),
  ]

  const registry = registryUnread(portfolio.data?.errors)

  const choose = (item: PaletteItem) => {
    const { target } = item
    recordUse(item.id)
    restoreFocus.current = false
    onClose()
    // One transition: the URL sync must never see the filter cleared while the old address is still showing.
    startTransition(() => {
      if (target.type === 'chat') {
        setSearch('')
        openChat(target.id)
        void navigate('/chat')
      } else {
        if (target.clearSearch) setSearch('')
        void navigate(target.to)
      }
    })
  }

  const onKeyDown = (e: ReactKeyboardEvent) => {
    e.stopPropagation()
    if (e.nativeEvent.isComposing) return
    if (e.key === 'Tab') {
      e.preventDefault()
    } else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      const next = results[(active + (e.key === 'ArrowDown' ? 1 : results.length - 1)) % results.length]
      if (next) setActiveId(next.id)
    } else if (e.key === 'Enter') {
      e.preventDefault()
      const item = results[active]
      if (item) choose(item)
    }
  }

  return (
    <div
      className="fixed inset-0 z-[60] flex items-start justify-center bg-scrim/60 px-4 pt-[12vh]"
      onMouseDown={(e) => {
        // The focus stays in the input; a click outside the box closes it.
        if (e.target !== inputRef.current) e.preventDefault()
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <div role="dialog" aria-modal="true" aria-label="Command palette" onKeyDown={onKeyDown} className="glass-strong flex max-h-[70vh] w-full max-w-[620px] flex-col overflow-hidden rounded-panel anim-fade-up">
        <input
          ref={inputRef}
          role="combobox"
          aria-label="Search everything"
          aria-expanded="true"
          aria-controls="hb-palette-results"
          aria-autocomplete="list"
          aria-activedescendant={results.length ? `hb-palette-option-${active}` : undefined}
          value={query}
          onChange={(e) => {
            setQuery(e.target.value)
            setActiveId(null)
          }}
          placeholder="Jump to a page, project, person, card, agent, chat or job"
          autoComplete="off"
          spellCheck={false}
          className="w-full border-b border-line bg-transparent px-4 py-3 text-[14px] text-fg outline-none placeholder:text-fg-4"
        />
        <ul id="hb-palette-results" role="listbox" aria-label="Results" className="min-h-0 flex-1 overflow-y-auto p-1.5">
          {results.map((item, i) => (
            <li
              key={item.id}
              id={`hb-palette-option-${i}`}
              role="option"
              aria-selected={i === active}
              onMouseMove={() => setActiveId(item.id)}
              onClick={() => choose(item)}
              className={cn('flex cursor-pointer items-center gap-3 rounded-md px-2.5 py-1.5', i === active ? 'bg-accent-soft text-fg' : 'text-fg-2')}
            >
              <span className="w-14 shrink-0 text-[10.5px] text-fg-3 label-caps">{KIND_LABEL[item.kind]}</span>
              <span className="min-w-0 flex-1">
                <span className="block truncate text-[13px] font-medium">{item.label}</span>
                <span className="block truncate text-[11.5px] text-fg-3">{item.detail}</span>
              </span>
            </li>
          ))}
        </ul>
        {results.length === 0 && (
          <p role="status" className="px-4 pb-3 text-[12.5px] text-fg-3">
            No matches for “{query.trim()}”.
          </p>
        )}
        <div data-testid="palette-notes" className="border-t border-line px-4 py-2 text-[11px] text-fg-3">
          {loading.length > 0 && <p>Still loading: {loading.join(', ')}.</p>}
          {down.length > 0 && <p className="text-unranked">Not searched (unavailable): {down.join(', ')}.</p>}
          {registry && <p className="text-unranked">Project status and priority unknown. Could not read {registry}.</p>}
          <p className="text-fg-4">
            {ranked.length > SHOWN && `${ranked.length - SHOWN} more, keep typing. `}↑↓ move · Enter open · Esc close
          </p>
        </div>
      </div>
    </div>
  )
}
