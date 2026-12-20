import { useEffect, type ReactNode } from 'react'
import { useLocation, useNavigate } from 'react-router'
import { LeftRail, NAV_ITEMS } from './LeftRail'
import { StatusStrip } from './StatusStrip'
import { ContextDrawer } from '../drawer/ContextDrawer'
import { useUi } from '../../state/ui'
import { useBoard } from '../../api/queries'

function isTypingTarget(el: EventTarget | null): boolean {
  if (!(el instanceof HTMLElement)) return false
  const tag = el.tagName
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || el.isContentEditable
}

/** Global hotkeys: 1–7 switch views (the rail items' keys), `/` focuses search, Esc closes panels. */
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
      const item = NAV_ITEMS.find((n) => n.key === e.key)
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
  // The project drawer belongs to the Map and Projects views only.
  const drawerRoute = location.pathname === '/map' || location.pathname === '/projects'

  return (
    <div className="flex h-full w-full overflow-hidden">
      <LeftRail attention={blocked} />
      <div className="flex min-w-0 flex-1 flex-col">
        <StatusStrip />
        <main className="relative min-h-0 flex-1 overflow-hidden" id="main">
          {children}
          {drawerRoute && <ContextDrawer />}
        </main>
      </div>
    </div>
  )
}
