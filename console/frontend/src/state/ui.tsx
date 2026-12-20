import { createContext, useCallback, useContext, useMemo, useRef, useState, type ReactNode } from 'react'
import type { AgentSource } from '../api/types'

export interface AgentRef {
  source: AgentSource
  id: string
}

export interface UiState {
  search: string
  setSearch: (q: string) => void
  /** Register the global search input so `/` can focus it. */
  searchRef: React.RefObject<HTMLInputElement | null>
  focusSearch: () => void

  selectedProject: string | null
  selectProject: (slug: string | null) => void

  selectedAgent: AgentRef | null
  selectAgent: (ref: AgentRef | null) => void

  /** Close whichever panel is open; returns true if something closed. */
  closePanels: () => boolean
}

const UiContext = createContext<UiState | null>(null)

export function UiProvider({ children, initialProject = null }: { children: ReactNode; initialProject?: string | null }) {
  const [search, setSearch] = useState('')
  const [selectedProject, selectProject] = useState<string | null>(initialProject)
  const [selectedAgent, selectAgent] = useState<AgentRef | null>(null)
  const searchRef = useRef<HTMLInputElement | null>(null)

  const focusSearch = useCallback(() => {
    const el = searchRef.current
    if (el) {
      el.focus()
      el.select()
    }
  }, [])

  const closePanels = useCallback(() => {
    let closed = false
    if (selectedAgent) {
      selectAgent(null)
      closed = true
    }
    if (selectedProject) {
      selectProject(null)
      closed = true
    }
    return closed
  }, [selectedAgent, selectedProject])

  const value = useMemo<UiState>(
    () => ({
      search,
      setSearch,
      searchRef,
      focusSearch,
      selectedProject,
      selectProject,
      selectedAgent,
      selectAgent,
      closePanels,
    }),
    [search, focusSearch, selectedProject, selectedAgent, closePanels],
  )

  return <UiContext.Provider value={value}>{children}</UiContext.Provider>
}

export function useUi(): UiState {
  const ctx = useContext(UiContext)
  if (!ctx) throw new Error('useUi must be used inside <UiProvider>')
  return ctx
}
