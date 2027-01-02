/**
 * Today's `/office?job=<name>` links. The Office itself reads `?staff=`, so this sits beside it on that route:
 * `&report=1` opens the job's report viewer; without it the job becomes its person's card.
 */
import { useEffect } from 'react'
import { useSearchParams } from 'react-router'
import { useOffice } from '../../api/queries'
import { useUrlPatch } from '../../lib/urlState'
import { ReportViewer } from '../office/ReportViewer'

export function JobLink() {
  const [params] = useSearchParams()
  const patch = useUrlPatch()
  const job = params.get('job')
  const report = params.get('report') === '1'
  const office = useOffice()
  const slug = job && !report ? office.data?.staff.find((s) => s.job?.name === job)?.slug : undefined

  useEffect(() => {
    if (slug) patch({ job: null, staff: slug })
  }, [slug, patch])

  if (!job || !report) return null
  return <ReportViewer key={job} job={job} onClose={() => patch({ job: null, report: null })} />
}
