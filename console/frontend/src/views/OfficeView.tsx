/**
 * Office view (#/team?pane=office): the operator's company as an office floor seen from above. Every
 * person sits at a desk posed by what they are doing; click someone for their employee card (scorecard, Pause /
 * Resume, Fire…, the verdict on a finished job, the Chief of Staff's conversations), the raised hand for what they
 * wait on, an empty desk for who could fill it. Tabs: the floor, the org chart, and the former staff. With no company
 * yet it asks for the business's name ("Start my company"); the header shows the name with Rename. Data:
 * GET /api/office (refetched on the live `agents` / `board` events and every poll); actions:
 * POST /api/office/staff/{slug}/fire|pause|resume, POST /api/office/jobs/{name}/review, POST /api/office/show/{terminal},
 * POST /api/office/company and POST /api/office/company/rename.
 */
import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Building2 } from 'lucide-react'
import { Link, useSearchParams } from 'react-router'
import { api } from '../api/client'
import { qk, useOffice } from '../api/queries'
import type { Office, StaffActionResult, StaffMember, Vacancy } from '../api/types'
import { CompanyName, StartCompanyForm } from '../components/office/CompanyName'
import { ApprovalPanel, EmployeeCard, VacancyPanel } from '../components/office/EmployeeCard'
import { OfficeFloor, OfficeLegend, OfficeTicker } from '../components/office/OfficeFloor'
import { FormerStaff, OrgChart } from '../components/office/OrgChart'
import { RecordQuestion } from '../components/office/RecordQuestion'
import { plural, staffCounts, useOfficeActions } from '../components/office/office'
import '../components/office/office.css'
import { Freshness } from '../components/page/Freshness'
import { OfflineLine } from '../components/page/OfflineLine'
import { Problem } from '../components/page/Problem'
import { EmptyState, LoadingState } from '../components/ui/EmptyState'
import { Tabs } from '../components/ui/Tabs'
import { needsNote, UNCHECKED } from '../components/work/needsNote'
import { cn } from '../lib/cn'
import { useFirstReadError } from '../lib/keptError'
import { useUrlParam, useUrlPatch } from '../lib/urlState'
import { useUi } from '../state/ui'

type OfficeTab = 'floor' | 'org' | 'former'
const OFFICE_TABS: readonly OfficeTab[] = ['floor', 'org', 'former']

const notSent = () =>
  Promise.resolve<StaffActionResult>({ ok: false, slug: null, action: null, message: 'Not sent: the office could not be refreshed. Try again once it has been read.', error: null, reason: null })

/** The setup hint, with its `commands` shown as code. */
function HintText({ text }: { text: string }) {
  return (
    <>
      {text.split('`').map((part, i) =>
        i % 2 ? (
          <code key={i} className="rounded bg-tint/[0.06] px-1 py-px font-mono text-[11.5px] text-fg">
            {part}
          </code>
        ) : (
          <span key={i}>{part}</span>
        ),
      )}
    </>
  )
}

/** The verdicts themselves are on Work; from here they are one link away. */
function VerdictLink({ office }: { office: Office }) {
  const count = office.needs_you?.length ?? 0
  const note = needsNote(office)
  if (!count && !note) return null
  return (
    <div className="border-b border-line px-5 py-2 text-[12.5px]">
      {count > 0 && (
        <Link to="/work" className="font-medium text-unranked hover:underline">
          {count === 1 ? '1 job needs your decision' : `${count} jobs need your decision`}. Give your verdict on Work
        </Link>
      )}
      {note && (
        <p role="status" className="text-attention">
          {note}
        </p>
      )}
    </div>
  )
}

function Header({ office, tabs, freshness, stale = false }: { office?: Office; tabs?: ReactNode; freshness?: ReactNode; stale?: boolean }) {
  const c = office?.configured ? staffCounts(office) : null
  const escalated = office?.needs_you?.length ?? 0
  const parts = c
    ? [
        escalated > 0 && { key: 'escalated', text: `${escalated} ${escalated === 1 ? 'needs' : 'need'} you`, loud: true },
        c.working > 0 && { key: 'working', text: `${c.working} working` },
        c.waiting > 0 && { key: 'waiting', text: `${c.waiting} waiting for you`, loud: true },
        c.review > 0 && { key: 'review', text: `${c.review} waiting for staff review` },
        c.problem > 0 && { key: 'problem', text: `${c.problem} with a problem` },
        c.unknownEnding > 0 && { key: 'unknown-ending', text: `${c.unknownEnding} with an unknown ending` },
        c.paused > 0 && { key: 'paused', text: `${c.paused} paused` },
      ].filter((p): p is { key: string; text: string; loud?: boolean } => !!p)
    : []
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 border-b border-line px-5 py-2.5">
      <h1 className="text-[14px] font-semibold tracking-[-0.01em] text-fg">Office</h1>
      {office?.configured && office.company?.name && (
        <fieldset disabled={stale} className="contents">
          <CompanyName name={office.company.name} />
        </fieldset>
      )}
      {c && (
        <span className="text-[12px] text-fg-3" data-testid="office-counts">
          {plural(c.staff, 'person', 'people')} on staff
          {parts.length > 0 && ': '}
          {parts.map((p, i) => (
            <span key={p.key}>
              {i > 0 && ', '}
              <span className={cn(p.loud && 'font-medium text-unranked')}>{p.text}</span>
            </span>
          ))}
          {c.vacant > 0 && `. ${c.vacant === 1 ? '1 empty seat' : `${c.vacant} empty seats`}`}
        </span>
      )}
      {freshness}
      {tabs && <div className="ml-auto">{tabs}</div>}
    </div>
  )
}

export function OfficeView() {
  const office = useOffice()
  const data = office.data
  const failed = useFirstReadError(office)
  const qc = useQueryClient()
  const { search } = useUi()
  const needle = search.trim().toLowerCase()
  const [tab, setTab] = useUrlParam<OfficeTab>('tab', 'floor', OFFICE_TABS)
  // The open panel is in the URL: `?staff=<slug>`, `?approval=<slug>` or `?seat=<empty seat>`.
  const [params] = useSearchParams()
  const patch = useUrlPatch()
  const staffSlug = params.get('staff')
  const approvalSlug = params.get('approval')
  const seat = params.get('seat')
  const slug = staffSlug ?? approvalSlug
  // The person as they were when the panel opened: their card stays up if they leave the staff list meanwhile.
  const [remembered, setRemembered] = useState<StaffMember | null>(null)
  const found = slug ? data?.staff.find((s) => s.slug === slug) : undefined
  const asked = remembered && remembered.slug === slug ? remembered : found
  useEffect(() => {
    if (found && remembered?.slug !== found.slug) setRemembered(found)
  }, [found, remembered])
  const actions = useOfficeActions()
  // The person or desk that opened the panel gets the keyboard focus back when it closes.
  const opener = useRef<HTMLElement | null>(null)

  const handlers = useMemo(() => {
    const open = (next: { staff?: string; approval?: string; seat?: string }, person: StaffMember | null) => {
      opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
      setRemembered(person)
      patch({ staff: null, approval: null, seat: null, ...next })
    }
    return {
      onOpenStaff: (s: StaffMember) => open({ staff: s.slug }, s),
      onOpenApproval: (s: StaffMember) => open({ approval: s.slug }, s),
      onOpenVacancy: (v: Vacancy) => open({ seat: v.seat }, null),
    }
  }, [patch])
  const closePanel = useCallback(() => {
    setRemembered(null)
    patch({ staff: null, approval: null, seat: null })
    const back = opener.current
    opener.current = null
    if (back?.isConnected) requestAnimationFrame(() => back.focus())
  }, [patch])
  const refetchOffice = () => void qc.invalidateQueries({ queryKey: qk.office })

  // Esc closes the open panel from anywhere on the page (the panel and the Fire dialog handle their own Esc first).
  const panelOpen = !!(slug || seat)
  useEffect(() => {
    if (!panelOpen) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || e.defaultPrevented) return
      const t = e.target
      if (t instanceof HTMLElement && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return
      closePanel()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [panelOpen, closePanel])

  // A failed refresh keeps the office on screen, but nothing is done on the strength of it.
  const stale = office.isError
  const freshness = data && (
    <Freshness
      at={data.generated_at}
      received={office.dataUpdatedAt}
      failed={stale}
      paused={office.fetchStatus === 'paused'}
      onRetry={() => void office.refetch()}
    />
  )
  const actionsOff = stale && <p className="border-b border-line px-5 py-1.5 text-[12px] text-attention">Actions are off until the office can be read again.</p>

  if (office.isLoading || !data) {
    return (
      <section aria-label="Office view" className="office flex size-full flex-col">
        <Header />
        {!failed && (office.fetchStatus === 'paused' ? <OfflineLine className="p-6" /> : <LoadingState className="p-6" label="Opening the office…" />)}
        {failed && (
          <div className="p-6">
            <Problem what="Could not read the office." error={failed} onRetry={() => void office.refetch()} />
          </div>
        )}
      </section>
    )
  }

  if (!data.configured) {
    return (
      <section aria-label="Office view" className="office flex size-full flex-col">
        <Header office={data} freshness={freshness} stale={stale} />
        {actionsOff}
        <div className="p-6">
          {data.can_start === false && data.needs_you === null && (
            <p role="status" className="mb-3 text-[12.5px] text-attention">
              {UNCHECKED}
            </p>
          )}
          {data.can_start !== false ? (
            <fieldset disabled={stale}>
              <StartCompanyForm />
            </fieldset>
          ) : (
            <EmptyState icon={Building2} title="Could not read your company" detail={<HintText text={data.setup_hint || 'The company has not been set up yet.'} />} />
          )}
        </div>
      </section>
    )
  }

  const tabs = (
    <Tabs<OfficeTab>
      label="Office views"
      value={tab}
      onChange={setTab}
      items={[
        { key: 'floor', label: 'Floor' },
        { key: 'org', label: 'Org chart' },
        { key: 'former', label: 'Former staff', count: data.alumni.length },
      ]}
    />
  )

  const current = (slug: string) => data.staff.find((s) => s.slug === slug)
  let side: ReactNode = null
  const vacancy = seat ? data.vacancies.find((x) => x.seat === seat) : undefined
  if (staffSlug && asked) {
    const slug = staffSlug
    const staff = current(slug) ?? asked
    side = (
      <EmployeeCard
        key={slug}
        staff={staff}
        asked={asked}
        gone={!current(slug)}
        office={data}
        outcome={actions.outcomes[slug]}
        pending={actions.pending[slug]}
        onClose={closePanel}
        onPause={() => void actions.run(slug, 'pause', () => (stale ? notSent() : api.pauseStaff(slug)))}
        onResume={() => void actions.run(slug, 'resume', () => (stale ? notSent() : api.resumeStaff(slug)))}
        onFire={(req) => actions.run(slug, 'fire', () => (stale ? notSent() : api.fireStaff(slug, req)))}
        onReview={(verdict, note) => {
          const job = staff.job
          if (!job) return Promise.resolve({ kind: verdict, ok: false, text: `${staff.name} has no job to review.` })
          return actions.run(slug, verdict, () => (stale ? notSent() : api.reviewJob(job.name, { verdict, note })))
        }}
        onApprovalAnswered={refetchOffice}
        actionsOff={stale}
      />
    )
  } else if (approvalSlug && asked) {
    const slug = approvalSlug
    const staff = current(slug) ?? asked
    side = (
      <ApprovalPanel
        key={`approval-${slug}`}
        staff={staff}
        asked={asked}
        office={data}
        onClose={closePanel}
        onOpenCard={() => patch({ approval: null, staff: slug })}
        onAnswered={refetchOffice}
        actionsOff={stale}
      />
    )
  } else if (vacancy) {
    side = <VacancyPanel key={`vacancy-${vacancy.seat}`} vacancy={vacancy} office={data} onClose={closePanel} />
  }

  return (
    <section aria-label="Office view" className="office relative flex size-full flex-col">
      <Header office={data} tabs={tabs} freshness={freshness} stale={stale} />
      {actionsOff}
      {data.record_missing && (
        <fieldset disabled={stale}>
          <RecordQuestion />
        </fieldset>
      )}
      <VerdictLink office={data} />
      {tab === 'floor' && (
        <>
          <div className="min-h-0 flex-1 overflow-y-auto p-4" role="tabpanel" aria-label="Floor" data-testid="office-panel-floor">
            <div className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-2">
              <OfficeLegend />
              {needle && (
                <p className="ml-auto text-[11.5px] text-fg-3">
                  Highlighting people who match “{search.trim()}”
                </p>
              )}
            </div>
            <OfficeFloor office={data} needle={needle} handlers={handlers} actionsOff={stale} />
          </div>
          <OfficeTicker events={data.events} />
        </>
      )}
      {tab === 'org' && (
        <div className="min-h-0 flex-1 overflow-y-auto p-4" role="tabpanel" aria-label="Org chart" data-testid="office-panel-org">
          <OrgChart office={data} needle={needle} onOpenStaff={handlers.onOpenStaff} onOpenVacancy={handlers.onOpenVacancy} />
        </div>
      )}
      {tab === 'former' && (
        <div className="min-h-0 flex-1 overflow-y-auto p-4" role="tabpanel" aria-label="Former staff" data-testid="office-panel-former">
          <FormerStaff alumni={data.alumni} />
        </div>
      )}
      {side}
    </section>
  )
}
