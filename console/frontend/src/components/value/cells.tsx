/** What a model's or a person's tokens bought, as table cell contents. Used by the person table and by Usage's model table. */
import { changeWords, jobTokensShort, plural, tokens, unreadStores, type UsageValue, type ValueRow } from './value'

/** `short`: jobs' tokens could not all be read, so a job may be missing and nothing is ranked. */
export function ValueCell({ row, minJobs, short }: { row: ValueRow; minJobs: number; short: boolean }) {
  const v = row.value
  if (!v || v.jobs === null) return <>n/a</>
  if (v.jobs === 0) return short ? <>unknown</> : <NoJobs />
  return (
    <>
      <span className="block text-fg">{v.tokens_per_result !== null ? `${tokens(v.tokens_per_result)} per result` : short ? 'unknown' : 'No results'}</span>
      <span className="block text-[11px] text-fg-3">
        {short && !v.results ? 'n/a' : (v.results ?? 'n/a')} of {plural(v.jobs, 'job')}
        {short ? ' · not ranked: tokens incomplete' : v.rank !== null ? ` · rank ${v.rank}` : v.jobs < minJobs ? ' · too few to rank' : ' · nothing to rank against'}
      </span>
    </>
  )
}

function NoJobs() {
  return <span className="text-fg-3">No build jobs to count yet</span>
}

/** "from 2.0M, 9 sessions", or "none used then". `short`: a store could not be read, so no figure means unknown. */
export function beforeWords(row: ValueRow, behind: string, short = false): string {
  if (short && row.tokens_before === null) return 'the week before: unknown'
  return row.tokens_before === 0 ? 'none used then' : `from ${tokens(row.tokens_before)}, ${plural(row.behind_before, behind)}`
}

const CELL = 'min-w-[150px] px-2 py-1.5 text-[11.5px] tabular-nums text-fg-2'

/**
 * The two value cells of one model. `value` is undefined until it is read. The backend lists every model used in the
 * last two weeks or with a build job to count, so a model missing from a list that was read has neither.
 */
export function ModelValueCells({ model, value, loading }: { model: string; value: UsageValue | undefined; loading: boolean }) {
  const list = value?.by_model
  const row = list?.find((r) => r.key === model)
  const unknown = loading ? 'Reading…' : 'n/a'
  const short = unreadStores(value).length > 0
  return (
    <>
      <td data-testid="model-week" className={CELL}>
        {row ? (
          <>
            <span className="block text-fg">{changeWords(row.change_pct) ?? (short ? 'Change unknown' : 'n/a')}</span>
            <span className="block text-[11px] text-fg-3">{short && row.tokens === null ? 'Tokens unknown' : `${tokens(row.tokens)}, ${plural(row.behind, 'session')}`}</span>
            <span className="block text-[11px] text-fg-3">{beforeWords(row, 'session', short)}</span>
          </>
        ) : value && list && !short ? (
          <span className="text-fg-3">Not used in the {value.week_days * 2} days before the last reading</span>
        ) : short ? (
          'unknown'
        ) : (
          unknown
        )}
      </td>
      <td data-testid="model-value" className={CELL}>
        {row && value ? <ValueCell row={row} minJobs={value.min_jobs} short={jobTokensShort(value)} /> : list && value?.counted ? <NoJobs /> : unknown}
      </td>
    </>
  )
}
