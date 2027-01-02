import { useBoard, usePortfolio } from '../api/queries'
import { UnreadBoards } from '../components/board/UnreadBoards'
import { ProjectMap } from '../components/map/ProjectMap'
import { useReadingOld } from '../components/page/Freshness'
import { OfflineLine } from '../components/page/OfflineLine'
import { Problem } from '../components/page/Problem'
import { PORTFOLIO_OLD_MS, projectCardsUnknown, unreadBoards } from '../components/shell/boardUnread'
import { ErrorState, LoadingState, EmptyState } from '../components/ui/EmptyState'
import { useUi } from '../state/ui'
import { UnreadProjects } from './ProjectsView'
import { Radar } from 'lucide-react'

export function MapView() {
  const portfolio = usePortfolio()
  const board = useBoard()
  const age = useReadingOld(portfolio.dataUpdatedAt, { limit: PORTFOLIO_OLD_MS, paused: portfolio.fetchStatus === 'paused' })
  const boardAge = useReadingOld(board.dataUpdatedAt, { paused: board.fetchStatus === 'paused' })
  const { selectedProject, selectProject, search } = useUi()

  if (portfolio.isLoading) return <LoadingState className="p-6" label="Loading portfolio…" />
  if (portfolio.isError && !portfolio.data) return <ErrorState error={portfolio.error} what="the portfolio" className="m-6" />
  const data = portfolio.data
  if (!data) return portfolio.fetchStatus === 'paused' ? <OfflineLine className="p-6" /> : null
  const errors = data.errors ?? []
  if (data.available === false) {
    return <EmptyState icon={Radar} tone="warn" title="Projects unknown" detail={`The project list could not be read: ${errors.join('; ')}.`} className="m-6" />
  }
  // Without PROJECTS.md or a brief, an empty list is not known to be all of them.
  if (data.projects.length === 0 && errors.some((e) => e.startsWith('PROJECTS.md:') || e.startsWith('projects/'))) {
    return <EmptyState icon={Radar} tone="warn" title="Projects unknown" detail={`Could not read ${errors.join('; ')}.`} className="m-6" />
  }
  if (data.projects.length === 0 && (portfolio.isError || age.old)) {
    return <EmptyState icon={Radar} tone="warn" title="Projects unknown" detail="The last reading of the projects listed none, and it is not current." className="m-6" />
  }
  if (data.projects.length === 0) {
    return (
      <EmptyState
        icon={Radar}
        title="No projects in the portfolio"
        detail={`PROJECTS.md under ${data.workspace} lists no projects.`}
        className="m-6"
      />
    )
  }

  return (
    <section aria-label="Map view" className="flex size-full flex-col">
      {board.isError && !board.data && (
        <div className="px-5 pt-3">
          <Problem what="Could not read the cards." error={board.error} onRetry={() => void board.refetch()} />
        </div>
      )}
      <UnreadBoards boards={unreadBoards(board.data)} className="mx-5 mt-3" />
      <UnreadProjects errors={errors} className="mx-5 mt-3" />
      <div className="min-h-0 flex-1">
        <ProjectMap
          portfolio={data}
          tasks={board.data?.tasks ?? []}
          cardsUnknown={projectCardsUnknown(board, boardAge.old)}
          selected={selectedProject}
          search={search}
          onSelect={(slug) => selectProject(slug)}
        />
      </div>
    </section>
  )
}
