/** The jobs escalated to the CEO, with his verdict buttons (POST /api/office/jobs/{name}/review). */
import { createContext, useContext, type ReactNode } from 'react'
import { api } from '../../api/client'
import { KEEP_READING, useOffice } from '../../api/queries'
import { MASTER_CONTROL } from '../../lib/names'
import { useFirstReadError } from '../../lib/keptError'
import { useUrlPatch } from '../../lib/urlState'
import { firstName, useOfficeActions } from '../office/office'
import { Freshness, useReadingOld } from '../page/Freshness'
import { Problem } from '../page/Problem'
import { plainTitle } from '../today/plain'
import { RawDetail } from '../ui/NoAnswer'
import { Details } from './Lists'
import { needsNote } from './needsNote'

const Verdicts = createContext<ReturnType<typeof useOfficeActions> | null>(null)

/** Keeps his verdicts above the pages: leaving Work and coming back must not offer a job he has already answered. */
export function VerdictProvider({ children }: { children: ReactNode }) {
  return <Verdicts.Provider value={useOfficeActions()}>{children}</Verdicts.Provider>
}

export function VerdictList() {
  const office = useOffice()
  const actions = useContext(Verdicts)!
  const patch = useUrlPatch()
  const data = office.data
  const { old } = useReadingOld(office.dataUpdatedAt, { paused: office.fetchStatus === 'paused' })
  const failed = useFirstReadError(office)
  // A roster that cannot be read still answers 200, with an empty list; its hint says why.
  const problem = !data ? failed : !data.configured && data.can_start === false ? data.setup_hint || 'No reason was given.' : null
  if (problem) {
    return (
      <div className="px-5 py-2">
        <Problem what="Could not check which jobs need your decision." error={problem} onRetry={() => office.refetch(KEEP_READING)} />
      </div>
    )
  }
  if (!data) {
    // Offline, nothing is asked, and silence would read as "nothing needs you".
    return office.fetchStatus === 'paused' ? (
      <p role="status" className="px-5 py-2 text-[12.5px] text-attention">
        Not checked yet: this browser is offline.
      </p>
    ) : null
  }
  const items = data.needs_you ?? []
  // The Chief of Staff's own jobs and verdicts read as Master Control, as on Today and in the team feed.
  const chief = (slug: string) => !!data.chief_of_staff && slug === data.chief_of_staff
  const stale = (office.isError || old) && (
    <Freshness at={data.generated_at} received={office.dataUpdatedAt} failed={office.isError} old={old} what="the jobs that need your decision" />
  )
  // With no company yet there is nothing to check.
  const note = data.configured ? needsNote(data) : null
  if (!items.length && !note) return stale ? <div className="border-b border-line px-5 py-2">{stale}</div> : null
  return (
    <section aria-label="Needs you" className="max-h-56 overflow-y-auto border-b border-line px-5 py-2.5">
      <h2 className="text-[12px] font-semibold text-unranked">Needs you</h2>
      {stale}
      {note && (
        <p role="status" className="mt-1 text-[12.5px] text-attention">
          {note}
        </p>
      )}
      <ul className="mt-1 space-y-1.5">
        {items.map((item) => {
          // One escalation: a person can have two, and a job sent back can be escalated again.
          const key = `${item.job} ${item.at}`
          const outcome = actions.outcomes[key]
          const busy = actions.pending[key] != null || outcome?.ok === true
          const review = (verdict: 'accept' | 'rework') => void actions.run(key, verdict, () => api.reviewJob(item.job, { verdict }))
          const who = chief(item.slug) ? MASTER_CONTROL : item.name
          return (
            <li key={key} className="text-[12.5px] text-fg-2">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <span className="text-fg">
                  {who}: {plainTitle(item.task || item.job) ?? `Job for ${who}`}
                </span>
                <span>
                  {chief(item.by) ? MASTER_CONTROL : firstName(item.by_name)} escalated it: {item.reason}
                </span>
                {/* That job's report: the person's card shows their newest job, or is gone. */}
                <button type="button" onClick={() => patch({ job: item.job, report: '1' }, { replace: false })} className="text-accent-strong hover:underline">
                  Open
                </button>
                <button type="button" disabled={busy} onClick={() => review('accept')} className="rounded-md border border-accent/50 bg-accent-soft px-2 py-0.5 text-[12px] text-fg disabled:opacity-45">
                  Accept
                </button>
                <button type="button" disabled={busy} onClick={() => review('rework')} className="rounded-md border border-line-strong bg-tint/5 px-2 py-0.5 text-[12px] disabled:opacity-45">
                  Send back
                </button>
                {outcome && (
                  <span role={outcome.ok ? 'status' : 'alert'} className={outcome.ok ? 'text-fg' : 'text-attention'}>
                    {outcome.ok ? 'Recorded' : outcome.text}
                  </span>
                )}
              </div>
              {outcome?.raw && <RawDetail text={outcome.raw} />}
              <Details lines={[item.task, item.job]} />
            </li>
          )
        })}
      </ul>
    </section>
  )
}
