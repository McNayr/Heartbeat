/**
 * Work (`/work`): what is being built and what got done. Your verdicts sit on top; `pane=` picks the board (with its
 * own `view`, `sort`, `dir`), what finished today or what is next. `job=<name>&report=1` opens a report over it.
 */
import { useSearchParams } from 'react-router'
import { useToday } from '../api/queries'
import { JobLink } from '../components/today/JobLink'
import { Tabs } from '../components/ui/Tabs'
import { FinishedList, NextList } from '../components/work/Lists'
import { VerdictList } from '../components/work/VerdictList'
import { usePane } from '../lib/urlState'
import { BoardView } from './BoardView'

const PANES = ['board', 'finished', 'next'] as const

export function WorkPage() {
  const [pane, setPane] = usePane(PANES)
  const [params] = useSearchParams()
  const today = useToday()
  return (
    <section aria-label="Work view" className="flex size-full flex-col">
      <div className="flex items-center gap-3 border-b border-line px-5 py-1.5">
        <span className="text-[14px] font-semibold text-fg">Work</span>
        <Tabs
          size="sm"
          label="Work sections"
          value={pane}
          onChange={setPane}
          items={[
            { key: 'board', label: 'Board' },
            // No zero: an empty list can be one that could not be read.
            { key: 'finished', label: 'Finished today', count: today.data?.finished_today.length || null },
            { key: 'next', label: 'Next up', count: today.data?.next_up.length || null },
          ]}
        />
      </div>
      <VerdictList />
      <div className="relative min-h-0 flex-1">
        {pane === 'board' && <BoardView />}
        {pane === 'finished' && <FinishedList />}
        {pane === 'next' && <NextList />}
      </div>
      {params.get('report') === '1' && <JobLink />}
    </section>
  )
}
