/**
 * Decided without you (`/decisions`): every verdict and decision in the company's ledger that was not the CEO's.
 * `job=<name>&report=1` opens that job's report over the list.
 */
import { useSearchParams } from 'react-router'
import { PageHeader } from '../components/chrome/PageHeader'
import { DecisionList } from '../components/decisions/DecisionList'
import { JobLink } from '../components/today/JobLink'

export function DecisionsPage() {
  const [params] = useSearchParams()
  return (
    <section aria-label="Decisions page" className="flex size-full flex-col">
      <PageHeader title="Decided without you" meta="Verdicts and decisions from the company record" />
      <div className="min-h-0 flex-1 overflow-y-auto">
        <DecisionList />
      </div>
      {/* it reads the Office, so only while a report is asked for */}
      {params.get('report') === '1' && <JobLink />}
    </section>
  )
}
