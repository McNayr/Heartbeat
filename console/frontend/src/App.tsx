import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useState, type ReactNode } from 'react'
import { HashRouter, Navigate, Route, Routes } from 'react-router'
import { Shell } from './components/shell/Shell'
import { ChatProvider } from './state/chat'
import { LiveProvider } from './state/live'
import { UiProvider } from './state/ui'
import { ActivityView } from './views/ActivityView'
import { AgentsView } from './views/AgentsView'
import { BoardView } from './views/BoardView'
import { ChatView } from './views/ChatView'
import { LanesView } from './views/LanesView'
import { MapView } from './views/MapView'
import { OfficeView } from './views/OfficeView'
import { ProjectsView } from './views/ProjectsView'
import { UsageView } from './views/UsageView'

export function createQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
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
          <UiProvider>{children}</UiProvider>
        </ChatProvider>
      </LiveProvider>
    </QueryClientProvider>
  )
}

export function AppRoutes() {
  return (
    <Shell>
      <Routes>
        <Route path="/" element={<Navigate to="/map" replace />} />
        <Route path="/map" element={<MapView />} />
        <Route path="/projects" element={<ProjectsView />} />
        <Route path="/agents" element={<AgentsView />} />
        <Route path="/office" element={<OfficeView />} />
        <Route path="/board" element={<BoardView />} />
        <Route path="/chat" element={<ChatView />} />
        <Route path="/usage" element={<UsageView />} />
        <Route path="/lanes" element={<LanesView />} />
        <Route path="/activity" element={<ActivityView />} />
        <Route path="*" element={<Navigate to="/map" replace />} />
      </Routes>
    </Shell>
  )
}

export default function App() {
  return (
    <Providers>
      <HashRouter>
        <AppRoutes />
      </HashRouter>
    </Providers>
  )
}
