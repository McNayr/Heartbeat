import { useBoard, usePortfolio } from '../api/queries'
import { ProjectMap } from '../components/map/ProjectMap'
import { ErrorState, LoadingState, EmptyState } from '../components/ui/EmptyState'
import { useUi } from '../state/ui'
import { Radar } from 'lucide-react'

export function MapView() {
  const portfolio = usePortfolio()
  const board = useBoard()
  const { selectedProject, selectProject, search } = useUi()

  if (portfolio.isLoading) return <LoadingState className="p-6" label="Loading portfolio…" />
  if (portfolio.isError) return <ErrorState error={portfolio.error} what="the portfolio" className="m-6" />
  const data = portfolio.data
  if (!data) return null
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
    <section aria-label="Map view" className="size-full">
      <ProjectMap
        portfolio={data}
        tasks={board.data?.tasks ?? []}
        selected={selectedProject}
        search={search}
        onSelect={(slug) => selectProject(slug)}
      />
    </section>
  )
}
