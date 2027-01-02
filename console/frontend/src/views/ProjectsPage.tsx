/**
 * Projects (`/projects`): how each project is doing. `pane=` picks the list (the default), the map or the lanes; each
 * keeps its own params (`filter`, `quiet`). `project=<slug>` opens the drawer over the list or the map.
 */
import { usePortfolio } from '../api/queries'
import { useLaneActions } from '../components/lanes/lanes'
import { Freshness } from '../components/page/Freshness'
import { PORTFOLIO_OLD_MS } from '../components/shell/boardUnread'
import { Tabs } from '../components/ui/Tabs'
import { usePane } from '../lib/urlState'
import { LanesView } from './LanesView'
import { MapView } from './MapView'
import { ProjectsView } from './ProjectsView'

const PANES = ['list', 'map', 'lanes'] as const

interface Read {
  data: { generated_at: string } | undefined
  dataUpdatedAt: number
  fetchStatus: string
  isError: boolean
}

/** When the source was read, that it is old, or that it could not be refreshed. With nothing read, the section below says so instead. */
const Stamp = ({ read, limit }: { read: Read; limit: number }) =>
  read.data ? <Freshness at={read.data.generated_at} received={read.dataUpdatedAt} limit={limit} failed={read.isError} paused={read.fetchStatus === 'paused'} /> : null

// The lanes head themselves with their own stamp.
const PortfolioStamp = () => <Stamp read={usePortfolio()} limit={PORTFOLIO_OLD_MS} />

export function ProjectsPage() {
  const [pane, setPane] = usePane(PANES)
  // Held here, above the sections: a pending lane request and its result outlive a change of tab.
  const laneActions = useLaneActions()
  return (
    <section aria-label="Projects page" className="flex size-full flex-col">
      {/* No title here: the list and the lanes head themselves. */}
      <div className="flex items-center gap-3 border-b border-line px-5 py-1.5">
        <Tabs
          size="sm"
          label="Project sections"
          value={pane}
          onChange={setPane}
          items={[
            { key: 'list', label: 'List' },
            { key: 'map', label: 'Map' },
            { key: 'lanes', label: 'Lanes' },
          ]}
        />
        {/* Beside the tabs: the open drawer covers the right-hand end. */}
        {pane !== 'lanes' && <PortfolioStamp />}
      </div>
      <div className="relative min-h-0 flex-1">
        {/* Each section shows its own first read: taken off the page for an error, it would lose that error at the next asking. */}
        {pane === 'list' && <ProjectsView />}
        {pane === 'map' && (
          <>
            <h1 className="sr-only">Map</h1>
            <MapView />
          </>
        )}
        {pane === 'lanes' && <LanesView actions={laneActions} />}
      </div>
    </section>
  )
}
