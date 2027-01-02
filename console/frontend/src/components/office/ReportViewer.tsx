/**
 * One job's whole report (GET /api/office/jobs/{name}/report): the staff message as a header, the report as markdown,
 * the reviews given on it, and the whole answer as raw JSON. Opened from the employee card. A report is an agent's
 * text, so it never loads a picture from anywhere and its links open in a new tab.
 */
import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { useQuery } from '@tanstack/react-query'
import ReactMarkdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { X } from 'lucide-react'
import { ApiError, apiBase, fetchRead, fixtureResponse, usingFixtures } from '../../api/client'
import { cn } from '../../lib/cn'
import { isNoAnswer } from '../../lib/noAnswer'
import { NoAnswerLine, RawDetail } from '../ui/NoAnswer'
import { MASTER_CONTROL } from '../../lib/names'
import { absoluteTime, relativeTime } from '../../lib/time'
import { useLive } from '../../state/live'
import { parseStaffReport, type ParsedReport, type StaffMessage } from './ReportViewerParse'

interface JobReport {
  name: string
  runtime: string | null
  task: string
  status: 'done' | 'error' | 'closed' | 'running'
  exit: number | null
  finished_at: string | null
  report: string | null
  truncated: boolean
  /** `by_chief`: the Chief of Staff gave it. Absent otherwise, and when the staff list was not read. */
  reviews: Array<{ at: string | null; verdict: string; by: string; by_chief?: boolean; note: string | null }>
  /** What was not read: "ledger" (the reviews, not in full), "roster" (the staff list), "exit" (the exit file) and
   * "report" (a report file). Absent on an older backend. */
  unread?: string[]
}

async function readReport(name: string): Promise<JobReport> {
  const path = `/api/office/jobs/${encodeURIComponent(name)}/report`
  if (usingFixtures()) {
    const { status, body } = fixtureResponse('GET', path)
    if (status >= 300) throw new ApiError(status, path, body)
    return structuredClone(body) as JobReport
  }
  const res = await fetchRead(`${apiBase()}${path}`, { headers: { accept: 'application/json' } })
  const body: unknown = await res.json().catch(() => null)
  if (!res.ok || body === null) throw new ApiError(res.status, path, body)
  return body as JobReport
}

const KIND_LABEL: Record<StaffMessage['kind'], string> = { blocked: 'Blocked', approval: 'Approval', decision: 'Decision', fyi: 'For your information' }
const STATUS_LABEL: Record<StaffMessage['status'], string> = { done: 'Done', partial: 'Partly done', failed: 'Failed' }
const STATE_LABEL: Record<JobReport['status'], string> = { done: 'Finished', error: 'Stopped with a problem', closed: 'Closed', running: 'Still running' }

const COMPONENTS: Components = {
  a: ({ href, children }) => (
    <a href={href} target="_blank" rel="noreferrer noopener">
      {children}
    </a>
  ),
  img: ({ alt }) => <span>[image: {alt || 'no description'}]</span>,
}

function Chip({ children, className }: { children: ReactNode; className?: string }) {
  return <span className={cn('inline-flex h-[20px] items-center rounded-full border border-line-strong bg-tint/5 px-2 text-[11px] font-medium whitespace-nowrap text-fg-2', className)}>{children}</span>
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="contents">
      <dt className="text-fg-3">{label}</dt>
      <dd className="min-w-0 break-words whitespace-pre-wrap text-fg-2">{children}</dd>
    </div>
  )
}

const bullets = (items: string[]) => (
  <ul className="list-disc pl-4">
    {items.map((item, i) => (
      <li key={i}>{item}</li>
    ))}
  </ul>
)

function MessageHeader({ message: m }: { message: StaffMessage }) {
  return (
    <section aria-label="Staff message" data-testid="report-message" className="rounded-card border border-accent/40 bg-accent-soft p-3">
      <div className="flex flex-wrap items-center gap-1.5">
        <Chip>{KIND_LABEL[m.kind]}</Chip>
        <Chip className={m.status === 'done' ? 'border-active/40 text-active' : m.status === 'failed' ? 'border-attention/40 text-attention' : 'border-unranked/40 text-unranked'}>{STATUS_LABEL[m.status]}</Chip>
        <Chip>Risk {m.risk_class}</Chip>
      </div>
      <p className="mt-2 text-[14px] font-semibold text-fg">{m.headline}</p>
      {m.needs.length > 0 && <p className="mt-1 text-[12.5px] break-words text-fg-2">Next: {m.needs.join(', ')}</p>}
      <dl className="mt-2 grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-[12.5px] leading-relaxed">
        {m.want && <Field label="Wants">{m.want}</Field>}
        {m.why && <Field label="Why">{m.why}</Field>}
        <Field label="If nothing happens">{m.if_nothing}</Field>
        {m.options.length > 0 && (
          <Field label="Options">
            <ul className="space-y-0.5">
              {m.options.map((o) => (
                <li key={o.id}>
                  <span className="font-medium text-fg">{o.label}</span>: {o.effect}
                  {o.id === m.recommended && <Chip className="ml-1.5 border-accent/50 text-accent">Recommended</Chip>}
                </li>
              ))}
            </ul>
          </Field>
        )}
        {m.evidence.length > 0 && <Field label="Evidence">{bullets(m.evidence)}</Field>}
        <Field label="Not checked">{m.not_verified === null ? 'not stated' : m.not_verified.length ? bullets(m.not_verified) : 'Nothing: they say everything was checked.'}</Field>
        {m.undo && <Field label="Undo">{m.undo}</Field>}
        {m.log_line && <Field label="Log line">{m.log_line}</Field>}
        {m.doc_notes && <Field label="Doc notes">{m.doc_notes}</Field>}
      </dl>
    </section>
  )
}

function ReportContent({ data }: { data: JobReport }) {
  const parsed: ParsedReport | null = useMemo(() => (data.report?.trim() ? parseStaffReport(data.report) : null), [data.report])
  const body = parsed?.state === 'sorted' ? parsed.body : data.report
  const reviewsUnread = data.unread?.includes('ledger') ?? false
  return (
    <div className="space-y-3" data-testid="report-body">
      {data.truncated && (
        <p className="rounded-md border border-unranked/30 bg-unranked/10 px-3 py-2 text-[12px] text-unranked">
          This report is long: only the first 200 KB is shown, so its ending and summary may be missing.
        </p>
      )}
      {parsed?.state === 'sorted' && <MessageHeader message={parsed.message} />}
      {parsed?.state === 'unsorted' && (
        <p data-testid="report-unsorted" className="rounded-md border border-line bg-tint/5 px-3 py-2 text-[12px] text-fg-3">
          No summary header: {parsed.reason}.
        </p>
      )}
      {parsed ? (
        <div className="md break-words">
          <ReactMarkdown remarkPlugins={[remarkGfm]} components={COMPONENTS}>
            {body ?? ''}
          </ReactMarkdown>
        </div>
      ) : (
        <p className="text-[12.5px] text-fg-3">
          {data.unread?.includes('report')
            ? 'The report could not be read.'
            : data.unread?.includes('exit')
              ? 'No report was found.'
              : data.status === 'running'
                ? 'No report yet. This job is still running.'
                : 'This job left no report.'}
        </p>
      )}
      {(data.reviews.length > 0 || reviewsUnread) && (
        <section aria-label="Reviews" className="border-t border-line pt-3">
          <h3 className="text-micro mb-1.5 text-fg-3">Reviews</h3>
          {reviewsUnread && <p className="mb-1 text-[12.5px] text-attention">Some company records could not be read, so reviews of this job may be missing.</p>}
          <ul className="space-y-1 text-[12.5px] text-fg-2">
            {data.reviews.map((r, i) => (
              <li key={i}>
                <span className="font-medium text-fg">{r.verdict}</span> by {r.by_chief ? MASTER_CONTROL : r.by}
                {r.at && ` · ${absoluteTime(r.at)}`}
                {r.note && `: ${r.note}`}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  )
}

export function ReportViewer({ job, onClose }: { job: string; onClose: () => void }) {
  const { pollInterval } = useLive()
  const [raw, setRaw] = useState(false)
  const titleId = useId()
  const closeRef = useRef<HTMLButtonElement>(null)
  const query = useQuery({
    // Under ['office'], so the live events and a verdict that refresh the Office refresh the report too.
    queryKey: ['office', 'report', job],
    queryFn: () => readReport(job),
    refetchInterval: (q) => (q.state.data?.status === 'running' ? pollInterval : false),
    retry: false,
  })
  const data = query.data

  useEffect(() => {
    const before = document.activeElement as HTMLElement | null
    closeRef.current?.focus()
    return () => before?.focus?.()
  }, [])

  return createPortal(
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-scrim/60 p-4"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        data-testid="report-viewer"
        // Focusable, so a click on the report's text keeps the focus (and so Escape) inside the viewer.
        tabIndex={-1}
        className="office glass-strong flex max-h-full w-full max-w-[820px] flex-col overflow-hidden rounded-panel outline-none anim-fade-up"
        onKeyDown={(e) => {
          // A portal's events still bubble to the employee card and the Office: this Escape is for the viewer only.
          if (e.key === 'Escape') {
            e.preventDefault()
            e.stopPropagation()
            onClose()
            return
          }
          if (e.key !== 'Tab') return
          const focusable = [...e.currentTarget.querySelectorAll<HTMLElement>('button, a[href]')]
          const first = focusable[0]
          const last = focusable.at(-1)
          if (!first || !last) return
          if (e.shiftKey && (document.activeElement === first || document.activeElement === e.currentTarget)) {
            e.preventDefault()
            last.focus()
          } else if (!e.shiftKey && document.activeElement === last) {
            e.preventDefault()
            first.focus()
          }
        }}
      >
        <header className="flex items-start gap-3 border-b border-line px-4 py-3">
          <div className="min-w-0 flex-1">
            <h2 id={titleId} className="truncate text-[15px] font-semibold tracking-[-0.01em] text-fg">
              {data?.task || 'Job report'}
            </h2>
            <p className="mt-0.5 truncate text-[12px] text-fg-3">
              <span className="font-mono">{job}</span>
              {data && ` · ${data.status === 'running' && data.unread?.includes('exit') ? 'State unknown' : (STATE_LABEL[data.status] ?? data.status)}`}
              {data?.status === 'error' && data.exit != null && ` (exit ${data.exit})`}
              {data?.finished_at && ` · ${relativeTime(data.finished_at)}`}
              {data?.runtime && ` · ${data.runtime}`}
            </p>
          </div>
          {data && (
            <button
              type="button"
              aria-pressed={raw}
              onClick={() => setRaw((v) => !v)}
              className={cn('rounded-md border px-2.5 py-1 text-[12px] font-medium transition-colors duration-150', raw ? 'border-accent/60 bg-accent-soft text-fg' : 'border-line-strong bg-tint/5 text-fg-2 hover:border-accent/50 hover:text-fg')}
            >
              Raw JSON
            </button>
          )}
          <button
            ref={closeRef}
            type="button"
            onClick={onClose}
            aria-label="Close report"
            className="rounded-md border border-transparent p-1 text-fg-3 transition-colors duration-150 hover:border-line-strong hover:bg-tint/5 hover:text-fg"
          >
            <X className="size-4" aria-hidden />
          </button>
        </header>
        <div className="min-h-0 flex-1 overflow-y-auto px-4 py-3">
          {query.isLoading && <p className="text-[12.5px] text-fg-3">Reading the report…</p>}
          {query.isError && !data && (
            <div role="alert" className="rounded-md border border-attention/40 bg-attention/10 px-3 py-2 text-[12.5px] text-attention">
              <p>The report could not be read. {isNoAnswer(query.error) ? null : query.error.message}</p>
              <NoAnswerLine error={query.error} />
              {isNoAnswer(query.error) && <RawDetail text={query.error.message} />}
              <button type="button" onClick={() => void query.refetch()} className="mt-1.5 rounded-md border border-attention/50 px-2.5 py-1 text-[12px] font-medium hover:bg-attention/15">
                Try again
              </button>
            </div>
          )}
          {data?.unread?.includes('roster') && <p className="mb-3 text-[12.5px] text-attention">The staff list could not be read, so names may be missing.</p>}
          {data?.unread?.includes('exit') && <p className="mb-3 text-[12.5px] text-attention">The exit file could not be read, so how this job ended is unknown.</p>}
          {data?.report && data.unread?.includes('report') && <p className="mb-3 text-[12.5px] text-attention">A report file could not be read, so this may not be the job's whole report.</p>}
          {data &&
            (raw ? (
              <pre data-testid="report-raw" className="overflow-x-auto rounded-md border border-line bg-well/40 p-2.5 font-mono text-[11.5px] whitespace-pre-wrap break-words text-fg-2">
                {JSON.stringify(data, null, 2)}
              </pre>
            ) : (
              <ReportContent data={data} />
            ))}
        </div>
      </div>
    </div>,
    document.body,
  )
}
