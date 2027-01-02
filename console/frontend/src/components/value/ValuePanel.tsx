/**
 * Which models and people give the most results per token: the answer, and the figures by person. It reads its own data.
 * The figures by model are columns of the model table on Usage (`ModelValueCells`).
 */
import { useState } from 'react'
import { useFirstReadError } from '../../lib/keptError'
import { Section } from '../chrome/Section'
import { Freshness, useReadingOld } from '../page/Freshness'
import { OfflineLine } from '../page/OfflineLine'
import { Problem } from '../page/Problem'
import { LoadingState } from '../ui/EmptyState'
import { ValueCell, beforeWords } from './cells'
import { best, changeWords, jobTokensShort, plural, storeNames, tokens, unreadStores, useUsageValue, weekWords, type UsageValue } from './value'

const ROWS = 5
/** The server reads this at most every five minutes, so it turns old later than the rest. */
const VALUE_OLD_MS = 15 * 60_000
const LINK = 'rounded-md text-[12px] text-fg-3 underline underline-offset-2 hover:text-fg'
const UNREAD: Record<string, string> = {
  tokens: 'No token records were found.',
  reviews: 'Could not read the reviews.',
  merges: 'Could not read the merges. Merged work with no closed review is left out, or counted as failed if its job ended with an error.',
}
/** The line for a token store that could not be read, wholly or in part. */
function storeWords(store: string): string {
  const name = storeNames([store])
  return store === 'hermes'
    ? `${name} could not be read in full; token totals are incomplete.`
    : `${name} could not be read in full; token totals and tokens per result are incomplete, and nothing is ranked.`
}

/** Shown under Details. The Console did answer here; the five minutes are the backend's CACHE_TTL_S. */
const JOBS_DETAIL = 'The Console answered, but it could not open its job records. It looks again at most once every 5 minutes.'

/** The answer in one or two sentences. It names a best only when the backend ranked one. */
export function valueSentence(data: UsageValue): string {
  const found = (
    [
      ['model', best(data.by_model)],
      ['person', best(data.by_person)],
    ] as const
  ).filter(([, rows]) => rows.length > 0)
  if (found.length > 0) {
    return found
      .map(([what, rows]) => {
        const each = `${tokens(rows[0]!.value!.tokens_per_result)} tokens per result`
        const names = rows.map((r) => r.name).join(' and ')
        return rows.length === 1 ? `Best value ${what}: ${names}, at ${each}.` : `Tied for best value ${what}: ${names}, at ${each}.`
      })
      .join(' ')
  }
  if (data.by_model === null || data.unread.length > 0) return 'Could not work out which gives the best value.'
  const ranked = [...data.by_model, ...(data.by_person ?? [])].some((r) => r.value?.rank != null)
  if (ranked) return 'No result is recorded for the ones with enough jobs to compare.'
  return `Too early to say which gives the best value. Comparing needs two with at least ${data.min_jobs} build jobs each that were accepted, merged, sent back or failed.`
}

function PersonTable({ data, notCurrent }: { data: UsageValue; notCurrent: boolean }) {
  const [all, setAll] = useState(false)
  const rows = data.by_person
  const short = jobTokensShort(data)
  const shown = all ? (rows ?? []) : (rows ?? []).slice(0, ROWS)
  const more = (rows?.length ?? 0) - shown.length
  return (
    <Section title="By person" hint="most tokens first">
      {rows === null || rows.length === 0 ? (
        <p className="px-4 pb-3 text-[12.5px] text-fg-3">{rows === null ? 'n/a: the jobs or their tokens could not be read.' : notCurrent || short ? 'Figures by person unknown.' :"No tokens could be tied to a person's job."}</p>
      ) : (
        <div className="overflow-x-auto px-4 pb-3">
          <table className="w-full text-left text-[12.5px] tabular-nums text-fg-2">
            <thead className="text-[11px] text-fg-3">
              <tr>
                <th scope="col" className="py-1 pr-3 font-normal">Person</th>
                <th scope="col" className="py-1 pr-3 font-normal">Tokens {weekWords(data)}</th>
                <th scope="col" className="py-1 pr-3 font-normal">Against the week before</th>
                <th scope="col" className="py-1 font-normal">Tokens per result, last {data.results_days} days</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {shown.map((row) => (
                <tr key={row.key} className="align-top">
                  <th scope="row" className="py-1.5 pr-3 font-normal text-fg">{row.name}</th>
                  <td className="py-1.5 pr-3">
                    <span className="block text-fg">{short && row.tokens === null ? 'unknown' : tokens(row.tokens)}</span>
                    <span className="block text-[11px] text-fg-3">{short && row.behind === null ? 'jobs unknown' : plural(row.behind, 'job')}</span>
                  </td>
                  <td className="py-1.5 pr-3">
                    <span className="block">{changeWords(row.change_pct) ?? (short ? 'unknown' : 'n/a')}</span>
                    <span className="block text-[11px] text-fg-3">{beforeWords(row, 'job', short)}</span>
                  </td>
                  <td className="py-1.5">
                    <ValueCell row={row} minJobs={data.min_jobs} short={short} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {more > 0 && (
            <button type="button" onClick={() => setAll(true)} className={LINK}>
              and {more} more
            </button>
          )}
        </div>
      )}
    </Section>
  )
}

export function ValuePanel() {
  const value = useUsageValue()
  const data = value.data
  const paused = value.fetchStatus === 'paused'
  const age = useReadingOld(value.dataUpdatedAt, { limit: VALUE_OLD_MS, paused })
  const retry = () => void value.refetch()
  const failed = useFirstReadError(value)
  if (!data) {
    return (
      <Section title="What the tokens bought">
        <div className="px-4 pb-3">
          {failed ? (
            <Problem what="Could not read what the tokens bought." error={failed} onRetry={retry} />
          ) : paused ? (
            <OfflineLine />
          ) : (
            <LoadingState label="Reading jobs and tokens…" />
          )}
        </div>
      </Section>
    )
  }
  const change = changeWords(data.change_pct)
  const stores = unreadStores(data)
  const short = stores.length > 0
  return (
    <div className="grid grid-cols-1 items-start gap-4 xl:grid-cols-2">
      <Section title="What the tokens bought" right={<Freshness at={data.generated_at} received={value.dataUpdatedAt} limit={VALUE_OLD_MS} failed={value.isError} paused={paused} old={age.old} />}>
        <div className="flex flex-col gap-1.5 px-4 pb-3 text-[12.5px] text-fg-2">
          <p className="text-[14px] break-words text-fg">{valueSentence(data)}</p>
          {data.unread.map((what) =>
            what === 'jobs' ? (
              <Problem key={what} what="Could not read the jobs." error={JOBS_DETAIL} onRetry={retry} />
            ) : (
              <p key={what}>{stores.includes(what) ? storeWords(what) : (UNREAD[what] ?? `Could not read: ${what}.`)}</p>
            ),
          )}
          <p>
            {short && data.tokens === null ? `Tokens ${weekWords(data)}: unknown.` : `${tokens(data.tokens)} tokens ${weekWords(data)}.`}{' '}
            {change ? `${change} against the week before.` : `Change since the week before: ${short ? 'unknown' : 'n/a'}.`}
          </p>
          <p>A result is a build job whose work was accepted or merged without being sent back. Fewer tokens per result is better value.</p>
          <p>Build jobs that failed or were sent back count against the figure. Jobs still waiting are left out. Reviews and other read-only jobs count in the token totals only.</p>
          {data.counted && (
            <p>
              Counted in the last {data.results_days} days: {plural(data.counted.results, 'result')}, {data.counted.sent_back ?? 'n/a'} sent back, {data.counted.failed ?? 'n/a'} failed.
            </p>
          )}
          <details>
            <summary className="cursor-pointer text-fg-3 hover:text-fg">What these figures cannot tell</summary>
            <ul className="mt-1 list-disc space-y-1 pl-5">
              {data.cannot_tell.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          </details>
        </div>
      </Section>
      <div className="flex min-w-0 flex-col gap-1.5">
        <PersonTable data={data} notCurrent={value.isError || age.old} />
        {data.tokens_without_person !== null && data.tokens_without_person > 0 && (
          <p className="px-4 text-[11.5px] text-fg-3">{tokens(data.tokens_without_person)} more tokens {weekWords(data)} could not be tied to a person&apos;s job.</p>
        )}
      </div>
    </div>
  )
}
