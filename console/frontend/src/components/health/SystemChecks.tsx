/**
 * The standing checks: what was checked, when, what it found and what to do. A panel for a page to mount
 * (`<SystemChecks />`); it reads its own data. Only a fresh pass on a fresh reading is green: a reading is old when a
 * refresh failed or is paused (offline), or when it is more than a few minutes old.
 */
import { useId, type ReactNode } from 'react'
import { useFirstReadError } from '../../lib/keptError'
import { absoluteTime, relativeTime } from '../../lib/time'
import type { Tone } from '../../lib/status'
import { Freshness, useReadingOld } from '../page/Freshness'
import { OfflineLine } from '../page/OfflineLine'
import { Chip } from '../ui/Chip'
import { LoadingState } from '../ui/EmptyState'
import { NoAnswerLine } from '../ui/NoAnswer'
import { useChecks, type Check, type ChecksResponse, type CheckStatus } from './api'

const LABEL: Record<CheckStatus, string> = {
  pass: 'Passed',
  fail: 'Failed',
  unknown: 'Unknown',
  stale: 'Out of date',
  never: 'Never run',
}

const green: Tone = { label: 'passed', color: 'var(--color-active)', chip: 'text-active bg-active/10 border-active/30' }
const old: Tone = { label: 'old reading', color: 'var(--color-fg-3)', chip: 'text-fg-2 bg-tint/5 border-line-strong' }
const bad: Tone = { label: 'attention', color: 'var(--color-attention)', chip: 'text-attention bg-attention/15 border-attention/50' }

const OLD_AFTER_MS = 3 * 60_000

const plural = (n: number) => (n === 1 ? 'check' : 'checks')

function sentence(data: ChecksResponse, readingOld: boolean): string {
  const total = data.checks.length
  const { pass, fail, unknown, stale, never } = data.counts
  if (!data.available) return 'This install has no standing checks, so nothing here is being checked.'
  if (data.errors.length > 0) return 'Not everything about the checks could be read.'
  if (total > 0 && never === total) return 'These checks have never run here.'
  if (data.ok) {
    return readingOld ? 'I cannot say the checks still pass.' : `All ${total} ${plural(total)} passed.`
  }
  const parts = [
    [fail, 'failed'],
    [unknown, 'unknown'],
    [stale, 'out of date'],
    [never, 'never run'],
  ]
    .filter(([n]) => n)
    .map(([n, word]) => `${n} ${word}`)
  return `${total - pass} of ${total} ${plural(total)} need attention: ${parts.join(', ')}.`
}

function Details({ children }: { children: ReactNode }) {
  return (
    <details className="mt-1 text-[11.5px] text-fg-3">
      <summary className="cursor-pointer">Details</summary>
      <div className="mt-1 font-mono break-words whitespace-pre-wrap">{children}</div>
    </details>
  )
}

/** `shared` is a row under advice said once for several checks: the group carries the line and the advice. */
function Row({ check, readingOld, shared = false }: { check: Check; readingOld: boolean; shared?: boolean }) {
  const passed = check.status === 'pass'
  return (
    <li className={shared ? 'py-1' : 'border-t border-line py-2'}>
      <div className="flex flex-wrap items-center gap-2">
        <Chip tone={passed ? (readingOld ? old : green) : bad}>{LABEL[check.status]}</Chip>
        <span className="text-[12.5px] text-fg">{check.question}</span>
      </div>
      <p className="mt-1 text-[11.5px] text-fg-3" title={check.checked_at ? absoluteTime(check.checked_at) : undefined}>
        {check.checked_at ? `Checked ${relativeTime(check.checked_at)}` : check.status === 'never' ? 'Never checked' : 'Time of the last check not known'}
        {check.out_of_date && check.status !== 'stale' && ', which is out of date'}
        {check.failing_since && `. Not passing since ${absoluteTime(check.failing_since)}`}
      </p>
      {!shared && check.fix && <p className="mt-0.5 text-[12.5px] text-fg-2">{check.fix}</p>}
      <Details>
        <p>{check.found ?? 'n/a'}</p>
        <p>Check: {check.id}</p>
      </Details>
    </li>
  )
}

/** Checks with the same state and the same advice, in the order each group first appears. */
function byAdvice(checks: Check[]): [string, Check[]][] {
  const groups = new Map<string, Check[]>()
  for (const check of checks) {
    const key = JSON.stringify(check.fix ? [check.status, check.fix] : [check.id])
    const group = groups.get(key)
    if (group) group.push(check)
    else groups.set(key, [check])
  }
  return [...groups]
}

function SharedAdvice({ checks, readingOld }: { checks: Check[]; readingOld: boolean }) {
  const adviceId = useId()
  const status = checks[0]?.status
  return (
    <li className="border-t border-line py-2">
      {/* What is wrong comes first: some advice only makes sense once the state has been named. */}
      {status && <p className="text-[12.5px] text-fg">{`${LABEL[status]}: ${checks.length} checks. For each:`}</p>}
      <p id={adviceId} className="text-[12.5px] text-fg-2">
        {checks[0]?.fix}
      </p>
      <ul aria-labelledby={adviceId} className="mt-1 border-l border-line-strong pl-3">
        {checks.map((c) => (
          <Row key={c.id} check={c} readingOld={readingOld} shared />
        ))}
      </ul>
    </li>
  )
}

function TryAgain({ label, onRetry }: { label: string; onRetry: () => void }) {
  return (
    <button type="button" onClick={onRetry} className="mt-2 rounded-md border border-line-strong bg-tint/5 px-2.5 py-1 text-[12px] text-fg-2 hover:text-fg">
      {label}
    </button>
  )
}

/** `retryLabel` lets a page with more than one retry button say which is which. */
export function SystemChecks({ retryLabel = 'Try again' }: { retryLabel?: string }) {
  const query = useChecks()
  const data = query.data
  const retry = () => query.refetch()
  const failed = query.isError
  const firstError = useFirstReadError(query)
  // No settling time here: an old reading is never green, not even for a moment.
  const age = useReadingOld(query.dataUpdatedAt, { limit: OLD_AFTER_MS, paused: query.fetchStatus === 'paused', settle: false })
  const readingOld = failed || age.old
  const attention = data?.checks.filter((c) => c.status !== 'pass') ?? []
  const passed = data?.checks.filter((c) => c.status === 'pass') ?? []

  return (
    <section aria-label="System checks" className="rounded-panel border border-line px-3 py-2">
      <h2 className="text-micro text-fg-2">System checks</h2>
      {!data && !firstError && (query.fetchStatus === 'paused' ? <OfflineLine /> : <LoadingState label="Reading the checks…" />)}
      {!data && firstError && (
        <div role="alert">
          <p className="text-[13.5px] font-semibold text-fg">Could not read the checks.</p>
          <NoAnswerLine error={firstError} />
          <TryAgain label={retryLabel} onRetry={retry} />
          <Details>{firstError instanceof Error ? firstError.message : firstError}</Details>
        </div>
      )}
      {data && (
        <>
          {/* an old reading may be from another day, so it gives its date */}
          <Freshness
            at={data.generated_at}
            received={query.dataUpdatedAt}
            failed={failed}
            old={readingOld}
            dated={readingOld}
            onRetry={readingOld ? retry : undefined}
            retryLabel={retryLabel}
          />
          <p className="mt-1 text-[13.5px] font-semibold text-fg">{sentence(data, readingOld)}</p>
          {data.errors.map((error) => (
            <div key={error.message} role="alert" className="mt-1">
              <p className="text-[12.5px] text-attention">{error.message}</p>
              <Details>{error.detail}</Details>
            </div>
          ))}
          {data.errors.length > 0 && <TryAgain label={retryLabel} onRetry={retry} />}
          {attention.length > 0 && (
            <ul className="mt-2">
              {byAdvice(attention).map(([key, checks]) =>
                checks.length > 1 ? (
                  <SharedAdvice key={key} checks={checks} readingOld={readingOld} />
                ) : (
                  checks.map((c) => <Row key={c.id} check={c} readingOld={readingOld} />)
                ),
              )}
            </ul>
          )}
          {passed.length > 0 && (
            <details className="mt-2 text-[12px] text-fg-3">
              <summary className="cursor-pointer">{passed.length} passed</summary>
              <ul className="mt-1">
                {passed.map((c) => (
                  <Row key={c.id} check={c} readingOld={readingOld} />
                ))}
              </ul>
            </details>
          )}
        </>
      )}
    </section>
  )
}
