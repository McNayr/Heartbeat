import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useState, type ReactNode } from 'react'
import { HashRouter, Navigate, Route, Routes, useLocation } from 'react-router'
import { QueueDrain } from './components/chat/QueueDrain'
import { Redirect } from './components/page/Redirect'
import { Shell } from './components/shell/Shell'
import { VerdictProvider } from './components/work/VerdictList'
import { ChatProvider } from './state/chat'
import { LiveProvider } from './state/live'
import { UiProvider } from './state/ui'
import { ReactiveBackground } from './themes/fx/ReactiveBackground'
import { ActivityView } from './views/ActivityView'
import { ChatView } from './views/ChatView'
import { DecisionsPage } from './views/DecisionsPage'
import { HelpView } from './views/HelpView'
import { ProjectsPage } from './views/ProjectsPage'
import { TeamPage } from './views/TeamPage'
import { TodayView } from './views/TodayView'
import { UsageView } from './views/UsageView'
import { VaultView } from './views/VaultView'
import { WorkPage } from './views/WorkPage'

export function createQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        // The Console is served from this machine: a browser that is offline can still read it.
        // Mutations keep the library default, which holds them offline and sends them later:
        // each one must set its own `networkMode`.
        networkMode: 'always',
        // 'always' turns this off by default, and a read that does not poll would keep its error.
        refetchOnReconnect: true,
        staleTime: 2_000,
        refetchOnWindowFocus: true,
        retry: 1,
      },
    },
  })
}

/** Providers without a router — used by tests that bring their own router. */
export function Providers({ children, client }: { children: ReactNode; client?: QueryClient }) {
  const [qc] = useState(() => client ?? createQueryClient())
  return (
    <QueryClientProvider client={qc}>
      <LiveProvider>
        <ChatProvider>
          <QueueDrain />
          <UiProvider>
            <VerdictProvider>{children}</VerdictProvider>
          </UiProvider>
        </ChatProvider>
      </LiveProvider>
    </QueryClientProvider>
  )
}

export function AppRoutes() {
  const { pathname, search } = useLocation()
  // The router ignores case and a trailing slash, but the pages compare the exact path: correct the address here, once.
  const clean = pathname.replace(/\/+$/, '').toLowerCase() || '/'
  if (clean !== pathname) return <Navigate to={{ pathname: clean, search }} replace />
  return (
    <Shell>
      <Routes>
        <Route path="/" element={<TodayView />} />
        <Route path="/projects" element={<ProjectsPage />} />
        <Route path="/team" element={<TeamPage />} />
        <Route path="/work" element={<WorkPage />} />
        <Route path="/chat" element={<ChatView />} />
        <Route path="/chat/steps" element={<ActivityView />} />
        <Route path="/usage" element={<UsageView />} />
        <Route path="/vault" element={<VaultView />} />
        <Route path="/help" element={<HelpView />} />
        <Route path="/decisions" element={<DecisionsPage />} />
        {/* Addresses from before Projects, Work and Team (bookmarks, and links the backend still sends). */}
        <Route path="/map" element={<Redirect />} />
        <Route path="/lanes" element={<Redirect />} />
        <Route path="/agents" element={<Redirect />} />
        <Route path="/office" element={<Redirect />} />
        <Route path="/board" element={<Redirect />} />
        <Route path="/activity" element={<Redirect />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Shell>
  )
}

export default function App() {
  return (
    <Providers>
      <ReactiveBackground />
      <HashRouter>
        <AppRoutes />
      </HashRouter>
    </Providers>
  )
}
