/**
 * Who handed work to whom: one lane per piece of work, from directive to builder to reviewer, sent back and merged.
 * Laid out like the tool-call lanes (name on the left, marks on the right), but in order, not to scale. A link no record
 * holds has a dashed outline and says so. A page mounts <Handoffs />; it needs only the router and the query client.
 */
import { useState } from 'react'
import { Link } from 'react-router'
import { cn } from '../../lib/cn'
import { useFirstReadError } from '../../lib/keptError'
import { absoluteTime, relativeTime } from '../../lib/time'
import { plural } from '../chat/toolNames'
import { Section } from '../chrome/Section'
import { Freshness, useReadingOld } from '../page/Freshness'
import { OfflineLine } from '../page/OfflineLine'
import { LoadingState } from '../ui/EmptyState'
import { NoAnswerLine } from '../ui/NoAnswer'
import { notThere, useHandoffs, type HandoffPiece, type HandoffStep } from './api'

/** Lanes shown before "Show older work". */
const FIRST = 6

const KIND: Record<HandoffStep['kind'], string> = {
  directive: 'Directive',
  built: 'Builder',
  review: 'Reviewer',
  sent_back: 'Sent back',
  merged: 'Merged',
}

const SOURCES: Record<string, string> = { roster: 'the team list', reports: 'job records', reviews: 'reviews', merges: 'merges' }

const BUTTON = 'rounded-md border border-line px-2.5 py-1 text-[12px] text-fg-2 hover:text-fg'

function When({ at, before }: { at: number; before?: string }) {
  const iso = new Date(at * 1000).toISOString()
  return (
    <time dateTime={iso} title={absoluteTime(iso)}>
      {before && `${before} `}
      {relativeTime(iso)}
    </time>
  )
}

function Step({ step, last }: { step: HandoffStep; last: boolean }) {
  // a missing link has no name to ask for, unless its record still gives one
  const who = step.person?.name ?? (step.missing ? 'Not recorded' : 'n/a')
  return (
    <li data-testid="handoff-step" data-kind={step.kind} data-missing={step.missing} className="flex max-w-full items-center gap-1.5">
      <div
        className={cn(
          'flex w-44 max-w-full flex-col gap-0.5 rounded-md border px-2 py-1.5',
          step.missing ? 'border-dashed border-line-strong' : step.kind === 'sent_back' ? 'border-attention' : 'border-line',
        )}
      >
        <span className={cn('text-[11px]', step.kind === 'sent_back' ? 'text-attention' : 'text-fg-3')}>{KIND[step.kind]}</span>
        <span className={cn('break-words text-[12.5px]', step.missing ? 'text-fg-3' : 'font-semibold text-fg')}>{who}</span>
        <span className="flex flex-wrap gap-x-1.5 text-[11px] text-fg-3">
          {step.started != null && <When at={step.started} before="started" />}
          {step.at != null ? <When at={step.at} before={step.started != null ? 'ended' : undefined} /> : step.started == null && <span>time n/a</span>}
        </span>
        <span className="break-words text-[11.5px] text-fg-2">{step.text}</span>
        {step.quote && (
          <span title={step.quote} className="line-clamp-3 break-words border-l-2 border-line pl-1.5 text-[11.5px] text-fg">
            {step.quote}
          </span>
        )}
        {step.open && step.kind === 'built' && (
          <Link to={step.open} className="self-start text-[11.5px] text-accent hover:underline">
            Open report
          </Link>
        )}
        {step.details && <code className="break-all text-[11px] text-fg-3">{step.details}</code>}
      </div>
      {!last && (
        <span aria-hidden className="text-[12px] text-fg-3">
          →
        </span>
      )}
    </li>
  )
}

function Lane({ piece }: { piece: HandoffPiece }) {
  const title = piece.title ?? 'n/a'
  const back = piece.steps.filter((s) => s.kind === 'sent_back').length
  return (
    <li data-testid="handoff-lane" className="grid gap-2 border-t border-line px-4 py-3 sm:grid-cols-[180px_minmax(0,1fr)]">
      <div className="min-w-0">
        <p className="break-words text-[12.5px] font-medium text-fg">{title}</p>
        <p className="break-words text-[11px] text-fg-3">
          {piece.project ?? 'project n/a'}
          {back > 0 && <span className="text-attention"> · sent back {plural(back, 'time')}</span>}
        </p>
      </div>
      <ol aria-label={`Handoffs of ${title}`} className="flex min-w-0 flex-wrap gap-1.5">
        {piece.steps.map((step, i) => (
          <Step key={i} step={step} last={i === piece.steps.length - 1} />
        ))}
      </ol>
    </li>
  )
}

/** The lines for chains never read. */
function FirstRead({ handoffs, retryLabel }: { handoffs: ReturnType<typeof useHandoffs>; retryLabel: string }) {
  const failed = useFirstReadError(handoffs)
  if (!failed) {
    if (!handoffs.isPending) return null
    return handoffs.fetchStatus === 'paused' ? <OfflineLine className="px-4 pb-3" /> : <LoadingState label="Loading the handoffs…" className="px-4 pb-3" />
  }
  if (notThere(failed)) return <p className="px-4 pb-3 text-[12.5px] text-fg-3">Handoffs are not available on this Console server. It does not have this route yet.</p>
  return (
    <div role="alert" className="flex flex-col items-start gap-2 px-4 pb-3 text-[12.5px] text-fg-2">
      <p>Could not read the handoffs.</p>
      <NoAnswerLine error={failed} />
      <button type="button" className={BUTTON} onClick={() => void handoffs.refetch()}>
        {retryLabel}
      </button>
      <details className="text-[11px] text-fg-3">
        <summary className="cursor-pointer">Details</summary>
        <code className="break-all">{failed instanceof Error ? failed.message : failed}</code>
      </details>
    </div>
  )
}

/** `retryLabel` lets a page with more than one retry button say which is which. */
export function Handoffs({ className, retryLabel = 'Try again' }: { className?: string; retryLabel?: string }) {
  const [all, setAll] = useState(false)
  const handoffs = useHandoffs()
  const { data: doc, isError, dataUpdatedAt, fetchStatus } = handoffs
  const age = useReadingOld(dataUpdatedAt, { paused: fetchStatus === 'paused' })
  const pieces = doc?.pieces ?? []
  const shown = all ? pieces : pieces.slice(0, FIRST)
  return (
    <Section title="Who handed work to whom" hint="a dashed box is a link no record holds" className={className}>
      {doc && (
        <div className="px-4 pb-2">
          <Freshness at={new Date(doc.generated_at * 1000).toISOString()} received={dataUpdatedAt} failed={isError} paused={fetchStatus === 'paused'} old={age.old} what="the handoffs" nameWhenOld />
        </div>
      )}
      {doc && doc.unread.length > 0 && (
        <p role="alert" className="px-4 pb-2 text-[12px] text-unranked">
          Could not read all of {doc.unread.map((s) => SOURCES[s] ?? s).join(', ')}. Work and links may be missing.
        </p>
      )}
      <FirstRead handoffs={handoffs} retryLabel={retryLabel} />
      {doc && pieces.length === 0 && doc.unread.length === 0 && (
        <p className="px-4 pb-3 text-[12.5px] text-fg-3">{isError || age.old ? 'Handoffs unknown.' : 'No work recorded yet.'}</p>
      )}
      {shown.length > 0 && (
        <ul aria-label="Pieces of work">
          {shown.map((piece) => (
            <Lane key={piece.id} piece={piece} />
          ))}
        </ul>
      )}
      {pieces.length > shown.length ? (
        <div className="border-t border-line px-4 py-2.5">
          <button type="button" className={BUTTON} onClick={() => setAll(true)}>
            Show older work
          </button>
        </div>
      ) : (
        doc && doc.older > 0 && <p className="border-t border-line px-4 py-2.5 text-[11.5px] text-fg-3">{plural(doc.older, 'older piece', 'older pieces')} of work not shown.</p>
      )}
    </Section>
  )
}
