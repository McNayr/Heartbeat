/**
 * Office view (#/office): the operator's company as an office floor seen from above. Every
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
import { api } from '../api/client'
import { qk, useOffice } from '../api/queries'
import type { Office, StaffMember, Vacancy } from '../api/types'
import { CompanyName, StartCompanyForm } from '../components/office/CompanyName'
import { ApprovalPanel, EmployeeCard, VacancyPanel } from '../components/office/EmployeeCard'
import { OfficeFloor, OfficeLegend, OfficeTicker } from '../components/office/OfficeFloor'
import { FormerStaff, OrgChart } from '../components/office/OrgChart'
import { plural, staffCounts, useOfficeActions } from '../components/office/office'
import '../components/office/office.css'
import { EmptyState, ErrorState, LoadingState } from '../components/ui/EmptyState'
import { Tabs } from '../components/ui/Tabs'
import { cn } from '../lib/cn'
import { absoluteTime, relativeTime } from '../lib/time'
import { useUi } from '../state/ui'

type OfficeTab = 'floor' | 'org' | 'former'

type Panel = { type: 'staff'; slug: string; asked: StaffMember } | { type: 'approval'; slug: string; asked: StaffMember } | { type: 'vacancy'; vacancy: Vacancy }

/** The setup hint, with its `commands` shown as code. */
function HintText({ text }: { text: string }) {
  return (
    <>
      {text.split('`').map((part, i) =>
        i % 2 ? (
          <code key={i} className="rounded bg-white/[0.06] px-1 py-px font-mono text-[11.5px] text-fg">
            {part}
          </code>
        ) : (
          <span key={i}>{part}</span>
        ),
      )}
    </>
  )
}

function Header({ office, tabs }: { office?: Office; tabs?: ReactNode }) {
  const c = office?.configured ? staffCounts(office) : null
  const parts = c
    ? [
        c.working > 0 && { key: 'working', text: `${c.working} working` },
        c.waiting > 0 && { key: 'waiting', text: `${c.waiting} waiting for you`, loud: true },
        c.review > 0 && { key: 'review', text: `${c.review} to review` },
        c.problem > 0 && { key: 'problem', text: `${c.problem} with a problem`, loud: true },
        c.paused > 0 && { key: 'paused', text: `${c.paused} paused` },
      ].filter((p): p is { key: string; text: string; loud?: boolean } => !!p)
    : []
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 border-b border-line px-5 py-2.5">
      <h1 className="text-[14px] font-semibold tracking-[-0.01em] text-fg">Office</h1>
      {office?.configured && office.company?.name && <CompanyName name={office.company.name} />}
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
      {office && (
        <span className="text-[11px] text-fg-4" title={absoluteTime(office.generated_at)}>
          updated {relativeTime(office.generated_at)}
        </span>
      )}
      {tabs && <div className="ml-auto">{tabs}</div>}
    </div>
  )
}

export function OfficeView() {
  const office = useOffice()
  const data = office.data
  const qc = useQueryClient()
  const { search } = useUi()
  const needle = search.trim().toLowerCase()
  const [tab, setTab] = useState<OfficeTab>('floor')
  const [panel, setPanel] = useState<Panel | null>(null)
  const actions = useOfficeActions()
  // The person or desk that opened the panel gets the keyboard focus back when it closes.
  const opener = useRef<HTMLElement | null>(null)

  const handlers = useMemo(() => {
    const open = (next: Panel) => {
      opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
      setPanel(next)
    }
    return {
      onOpenStaff: (s: StaffMember) => open({ type: 'staff', slug: s.slug, asked: s }),
      onOpenApproval: (s: StaffMember) => open({ type: 'approval', slug: s.slug, asked: s }),
      onOpenVacancy: (v: Vacancy) => open({ type: 'vacancy', vacancy: v }),
    }
  }, [])
  const closePanel = useCallback(() => {
    setPanel(null)
    const back = opener.current
    opener.current = null
    if (back?.isConnected) requestAnimationFrame(() => back.focus())
  }, [])
  const refetchOffice = () => void qc.invalidateQueries({ queryKey: qk.office })

  // Esc closes the open panel from anywhere on the page (the panel and the Fire dialog handle their own Esc first).
  useEffect(() => {
    if (!panel) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || e.defaultPrevented) return
      const t = e.target
      if (t instanceof HTMLElement && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return
      closePanel()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [panel, closePanel])

  if (office.isLoading || office.isError || !data) {
    return (
      <section aria-label="Office view" className="office flex size-full flex-col">
        <Header />
        {office.isLoading && <LoadingState className="p-6" label="Opening the office…" />}
        {office.isError && <ErrorState error={office.error} what="the office" className="m-6" />}
      </section>
    )
  }

  if (!data.configured) {
    return (
      <section aria-label="Office view" className="office flex size-full flex-col">
        <Header office={data} />
        <div className="p-6">
          {data.can_start !== false ? (
            <StartCompanyForm />
          ) : (
            <EmptyState icon={Building2} title="No company yet" detail={<HintText text={data.setup_hint || 'The company has not been set up yet.'} />} />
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
  if (panel?.type === 'staff') {
    const { slug, asked } = panel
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
        onPause={() => void actions.run(slug, 'pause', () => api.pauseStaff(slug))}
        onResume={() => void actions.run(slug, 'resume', () => api.resumeStaff(slug))}
        onFire={(req) => actions.run(slug, 'fire', () => api.fireStaff(slug, req))}
        onReview={(verdict, note) => {
          const job = staff.job
          if (!job) return Promise.resolve({ kind: verdict, ok: false, text: `${staff.name} has no job to review.` })
          return actions.run(slug, verdict, () => api.reviewJob(job.name, { verdict, note }))
        }}
        onApprovalAnswered={refetchOffice}
      />
    )
  } else if (panel?.type === 'approval') {
    const { slug, asked } = panel
    const staff = current(slug) ?? asked
    side = (
      <ApprovalPanel
        key={`approval-${slug}`}
        staff={staff}
        asked={asked}
        office={data}
        onClose={closePanel}
        onOpenCard={() => setPanel({ type: 'staff', slug, asked })}
        onAnswered={refetchOffice}
      />
    )
  } else if (panel?.type === 'vacancy') {
    const v = data.vacancies.find((x) => x.seat === panel.vacancy.seat) ?? panel.vacancy
    side = <VacancyPanel key={`vacancy-${v.seat}`} vacancy={v} office={data} onClose={closePanel} />
  }

  return (
    <section aria-label="Office view" className="office relative flex size-full flex-col">
      <Header office={data} tabs={tabs} />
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
            <OfficeFloor office={data} needle={needle} handlers={handlers} />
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
