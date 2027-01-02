import { useEffect, type ReactNode } from 'react'
import { useLocation, useNavigate } from 'react-router'
import { HIDDEN_KEYS, LeftRail, NAV_ITEMS } from './LeftRail'
import { StatusStrip } from './StatusStrip'
import { projectCardsUnknown } from './boardUnread'
import { useReadingOld } from '../page/Freshness'
import { ContextDrawer } from '../drawer/ContextDrawer'
import { CommandPalette } from '../palette/CommandPalette'
import { AskDrawer } from '../ask/AskDrawer'
import { NeedsMeAlerts } from '../alerts/NeedsMeAlerts'
import { useUi } from '../../state/ui'
import { useBoard } from '../../api/queries'

function isTypingTarget(el: EventTarget | null): boolean {
  if (!(el instanceof HTMLElement)) return false
  const tag = el.tagName
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || el.isContentEditable
}

/** Global hotkeys: the rail items' keys and the hidden ones switch views, `/` focuses search, Esc closes panels. */
export function useGlobalHotkeys() {
  const navigate = useNavigate()
  const { focusSearch, closePanels } = useUi()
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return
      if (e.key === 'Escape') {
        if (!isTypingTarget(e.target)) closePanels()
        return
      }
      if (isTypingTarget(e.target)) return
      if (e.key === '/') {
        e.preventDefault()
        focusSearch()
        return
      }
      const item = [...NAV_ITEMS, ...HIDDEN_KEYS].find((n) => n.key === e.key)
      if (item) {
        e.preventDefault()
        void navigate(item.to)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [navigate, focusSearch, closePanels])
}

export function Shell({ children }: { children: ReactNode }) {
  useGlobalHotkeys()
  const board = useBoard()
  const location = useLocation()
  const blocked = board.data?.tasks.filter((t) => t.status === 'blocked').length ?? 0
  const age = useReadingOld(board.dataUpdatedAt, { paused: board.fetchStatus === 'paused' })
  const cardsPartial = projectCardsUnknown(board, age.old)
  // The rail counts blocked staff jobs too; what of them was not read is only a `dispatch:` note.
  const jobsPartial = board.data?.errors?.some((e) => e.startsWith('dispatch:')) ?? false
  // The project drawer belongs to Projects' list and map only.
  const drawerRoute = location.pathname === '/projects' && new URLSearchParams(location.search).get('pane') !== 'lanes'

  return (
    <div className="flex h-full w-full overflow-hidden">
      <LeftRail attention={blocked} partial={cardsPartial || jobsPartial} unread={cardsPartial ? undefined : 'some staff jobs'} />
      <div className="flex min-w-0 flex-1 flex-col">
        <StatusStrip />
        <NeedsMeAlerts />
        <main className="relative isolate min-h-0 flex-1 overflow-hidden" id="main">
          {children}
          {drawerRoute && <ContextDrawer />}
        </main>
      </div>
      <CommandPalette />
      <AskDrawer />
    </div>
  )
}
