/** Progress: one overall bar whose title is its answer, then a thin bar per phase; a phase opens its items. */
import { useId, useState } from 'react'
import { useProgress, type ItemState, type Progress, type ProgressPhase, type ProgressProject } from '../../api/progress'
import { cn } from '../../lib/cn'
import { LoadingState } from '../ui/EmptyState'
import { MORE, Panel } from './Panel'
import { OpenLink } from './parts'
import { plainTitle, route } from './plain'
import { isoOf } from './time'

const STATE_WORDS: Record<ItemState, string> = { merged: 'done', in_review: 'in review', building: 'being built', not_started: 'not started' }

type Tally = { done: number; total: number }

/** 'unplanned' = no record of pieces; null = a count is missing, so nothing can be added up. */
function tally(phase: ProgressPhase): Tally | 'unplanned' | null {
  const c = phase.counts
  if (!c) return 'unplanned'
  const { merged, in_review, building, not_started, not_recorded } = c
  if (merged == null || in_review == null || building == null || not_started == null || not_recorded == null) return null
  const total = merged + in_review + building + not_started + not_recorded
  return total === 0 ? 'unplanned' : { done: merged, total }
}

function answer(phases: ProgressPhase[]): { title: string; sum: Tally | null } {
  const tallies = phases.map(tally)
  if (tallies.includes(null)) return { title: 'Progress could not be counted', sum: null }
  const known = tallies.filter((t): t is Tally => t !== null && t !== 'unplanned')
  if (known.length === 0) return { title: 'Not planned in detail yet', sum: null }
  const sum = known.reduce((a, b) => ({ done: a.done + b.done, total: a.total + b.total }))
  const planned = known.length < tallies.length ? 'planned ' : ''
  return { title: `The plan: ${sum.done} of ${sum.total} ${planned}pieces done`, sum }
}

/** Every plan and every count was read; no plan at all is also a read answer. */
export function progressRead(data: Progress | undefined): boolean {
  return !!data?.projects && data.errors.length === 0 && data.projects.every((p) => !p.error && p.phases.every((phase) => tally(phase) !== null))
}

const PHASES = 4

/** A short plan shows whole. A long one shows up to four unfinished phases, those in motion before those next. */
function inView(phases: ProgressPhase[]): boolean[] {
  if (phases.length <= PHASES) return phases.map(() => true)
  const moving = (p: ProgressPhase) => (p.counts?.in_review ?? 0) + (p.counts?.building ?? 0) > 0
  const finished = (p: ProgressPhase) => {
    const t = tally(p)
    return t !== null && t !== 'unplanned' && t.done === t.total
  }
  const open = phases.filter((p) => !finished(p))
  const chosen = new Set([...open.filter(moving), ...open.filter((p) => !moving(p))].slice(0, PHASES))
  return phases.map((p) => chosen.has(p))
}

function Bar({ sum, className, fill }: { sum: Tally; className: string; fill: string }) {
  return (
    <span aria-hidden className={cn('block overflow-hidden rounded-full bg-tint/10', className)}>
      <span className={cn('block h-full', fill)} style={{ width: `${(100 * sum.done) / sum.total}%` }} />
    </span>
  )
}

function PhaseRow({ phase, open, onToggle }: { phase: ProgressPhase; open: boolean; onToggle: () => void }) {
  const listId = useId()
  const t = tally(phase)
  const line = (
    <span className="flex items-center gap-2 px-1 py-0.5 text-[12.5px]">
      <span className="min-w-0 flex-1 truncate text-fg-2">{plainTitle(phase.name) ?? 'Unnamed phase'}</span>
      {t && t !== 'unplanned' ? (
        <>
          <Bar sum={t} className="h-1 w-20 shrink-0" fill="bg-tint/40" />
          <span className="shrink-0 text-[11px] tabular-nums text-fg-3">
            {t.done} of {t.total}
          </span>
        </>
      ) : (
        <span className="shrink-0 text-[11px] text-fg-3">{t === null ? 'n/a' : 'not planned in detail yet'}</span>
      )}
    </span>
  )
  if (phase.items.length === 0) return <li>{line}</li>
  return (
    <li>
      <button type="button" aria-expanded={open} aria-controls={open ? listId : undefined} onClick={onToggle} className="block w-full rounded-md text-left hover:bg-tint/[0.05]">
        {line}
      </button>
      {open && (
        <ul id={listId} className="max-h-40 overflow-y-auto pl-3">
          {phase.items.map((item, i) => (
            <li key={i}>
              <OpenLink to={route(item.open)} className="flex items-baseline gap-2 rounded-md px-1 text-[12px]">
                <span className="min-w-0 truncate text-fg-2">{plainTitle(item.item) ?? 'Unnamed piece'}</span>
                <span className="ml-auto shrink-0 text-[11px] text-fg-3">{item.state ? STATE_WORDS[item.state] : 'not recorded'}</span>
              </OpenLink>
            </li>
          ))}
        </ul>
      )}
    </li>
  )
}

const when = (p: ProgressProject): number => Date.parse(isoOf(p.updated_at) ?? '') || 0

export function ProgressPanel() {
  const progress = useProgress()
  const [chosen, setChosen] = useState<string | null>(null)
  const [openPhase, setOpenPhase] = useState<string | null>(null)
  const [whole, setWhole] = useState<string | null>(null)
  const data = progress.data

  // first answer only, as on the page: asking again after a failure resets isError
  if (!data && !progress.isFetched) {
    return (
      <Panel label="Progress" title="Progress">
        <LoadingState label="Reading progress…" />
      </Panel>
    )
  }
  const projects = data?.projects
  const readable = (projects ?? []).filter((p) => !p.error).sort((a, b) => when(b) - when(a))
  const broken = (projects?.length ?? 0) - readable.length
  const project = readable.find((p) => p.id === chosen) ?? readable[0]
  if (!project) {
    const nothing = projects?.length === 0 && data?.errors.length === 0
    return <Panel label="Progress" title={nothing ? 'No plan records progress yet' : 'Could not read progress'} />
  }
  const { title, sum } = answer(project.phases)
  const visible = whole === project.id ? project.phases.map(() => true) : inView(project.phases)
  const hidden = visible.filter((v) => !v).length
  return (
    <Panel label="Progress" title={title}>
      {sum && (
        <div role="img" aria-label={title}>
          <Bar sum={sum} className="h-2.5" fill="bg-accent" />
        </div>
      )}
      <ul className="grid grid-cols-1 gap-0.5">
        {project.phases.map((phase, i) => {
          const key = `${project.id}/${phase.id || i}`
          if (!visible[i]) return null
          return <PhaseRow key={key} phase={phase} open={openPhase === key} onToggle={() => setOpenPhase(openPhase === key ? null : key)} />
        })}
      </ul>
      {hidden > 0 && (
        <button type="button" onClick={() => setWhole(project.id)} className={cn(MORE, 'self-start')}>
          {hidden === project.phases.length ? `${hidden} finished phases` : `and ${hidden} more`}
        </button>
      )}
      {readable.length > 1 && (
        <p className="flex flex-wrap gap-2 text-[11.5px] text-fg-3">
          {readable.map((p, i) => (
            <button key={p.id || i} type="button" aria-pressed={p === project} onClick={() => setChosen(p.id)} className={cn('hover:text-fg', p === project && 'text-fg underline')}>
              {plainTitle(p.title, 40) ?? `Plan ${i + 1}`}
            </button>
          ))}
        </p>
      )}
      {broken > 0 && <p className="text-[12px] text-fg-3">Could not read {broken === 1 ? '1 plan' : `${broken} plans`}.</p>}
      {data!.errors.length > 0 && <p className="text-[12px] text-fg-3">This may be incomplete.</p>}
    </Panel>
  )
}
