import { KEEP_READING } from '../../../api/queries'
import { Unplug, Waypoints } from 'lucide-react'
import type { KeyboardEvent, ReactNode } from 'react'
import { useSearchParams } from 'react-router'
import { ApiError } from '../../../api/client'
import { cn } from '../../../lib/cn'
import { useUrlParam, useUrlPatch } from '../../../lib/urlState'
import { formatDuration, plainToolName, plural } from '../../chat/toolNames'
import { Freshness, useReadingOld } from '../../page/Freshness'
import { FirstRead } from '../../page/FirstRead'
import { EmptyState } from '../../ui/EmptyState'
import { Tabs } from '../../ui/Tabs'
import { CallInspector } from './CallInspector'
import { placeCalls, sourceName, STATUS_TEXT, useToolCalls, WINDOWS, type CallStatus, type Lane, type ToolCallsDocument } from './toolCalls'

const TRACK_PX = 18
const DIVISIONS = 5
const COLUMNS = 'grid grid-cols-[220px_minmax(0,1fr)]'

/** A call's mark. Shape tells the states apart as well as colour: failed is full height, no result is a dashed outline. */
function Mark({ status }: { status: CallStatus }) {
  return (
    <span
      aria-hidden
      className={cn(
        'block w-full rounded-[3px]',
        status === 'ok' && 'h-2 bg-tool',
        status === 'error' && 'h-4 bg-attention',
        status === 'pending' && 'h-2.5 border border-dashed border-accent bg-accent-soft',
      )}
    />
  )
}

/** Left and right move between a lane's marks, so a lane is one stop for the Tab key. */
function moveFocus(e: KeyboardEvent<HTMLElement>) {
  if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return
  const marks = [...e.currentTarget.querySelectorAll<HTMLButtonElement>('button')]
  const at = marks.indexOf(document.activeElement as HTMLButtonElement)
  const next = marks[at + (e.key === 'ArrowRight' ? 1 : -1)]
  if (at < 0 || !next) return
  e.preventDefault()
  next.focus()
}

function LaneRow({ lane, doc, selected, onSelect }: { lane: Lane; doc: ToolCallsDocument; selected: string | null; onSelect: (call: string) => void }) {
  const placed = placeCalls(lane.calls, doc.now, doc.minutes)
  const tracks = Math.max(1, ...placed.map((p) => p.track + 1))
  const failed = lane.calls.filter((c) => c.status === 'error').length
  const tabStop = placed.some((p) => p.call.id === selected) ? selected : placed.at(-1)?.call.id
  return (
    <li data-testid="agent-lane" data-lane={lane.id} className={cn(COLUMNS, 'border-b border-line py-1.5')}>
      <div className={cn('min-w-0 pr-3', lane.parent && 'pl-4')}>
        <p className="truncate text-[12.5px] font-medium text-fg" title={lane.cwd ?? undefined}>
          {lane.title ?? 'n/a'}
        </p>
        <p className="truncate text-[11px] text-fg-3">
          {lane.agent} · {plural(lane.calls.length, 'call')}
          {failed > 0 && <span className="text-attention"> · {failed} failed</span>}
        </p>
        {lane.truncated && (
          <p className="truncate text-[11px] text-fg-3" title="Only the end of a long transcript is read">
            Older calls not shown
          </p>
        )}
      </div>
      <div role="group" aria-label={`Tool calls of ${lane.agent}, ${lane.title ?? lane.session_id}`} onKeyDown={moveFocus} className="relative self-center" style={{ height: tracks * TRACK_PX }}>
        {placed.map(({ call, left, width, track }) => {
          const text = [plainToolName(call.tool), call.label, STATUS_TEXT[call.status], formatDuration(call.duration_s)].filter(Boolean).join(' · ')
          return (
            <button
              key={call.id}
              type="button"
              data-testid="call-mark"
              data-status={call.status}
              aria-label={text}
              aria-pressed={call.id === selected}
              title={text}
              tabIndex={call.id === tabStop ? 0 : -1}
              onClick={() => onSelect(call.id)}
              className={cn(
                'absolute flex min-w-[10px] items-center rounded-[4px] border border-transparent px-px hover:border-fg-3',
                call.id === selected && 'z-10 border-fg bg-tint/10',
              )}
              style={{ left: `min(${left}%, calc(100% - 10px))`, width: `${width}%`, top: track * TRACK_PX, height: TRACK_PX }}
            >
              <Mark status={call.status} />
            </button>
          )
        })}
      </div>
    </li>
  )
}

function Axis({ minutes }: { minutes: number }) {
  return (
    <div aria-hidden className={cn(COLUMNS, 'border-b border-line-strong pb-1 text-[11px] text-fg-3')}>
      <span>Agent</span>
      <div className="flex justify-between font-mono tabular-nums">
        {Array.from({ length: DIVISIONS + 1 }, (_, i) => minutes - (i * minutes) / DIVISIONS).map((ago) => (
          <span key={ago}>{ago === 0 ? 'now' : `-${ago} min`}</span>
        ))}
      </div>
    </div>
  )
}

function Legend() {
  return (
    <ul aria-label="Legend" className="flex flex-wrap items-center gap-4 text-[11.5px] text-fg-3">
      {(['ok', 'error', 'pending'] as const).map((status) => (
        <li key={status} className="flex items-center gap-1.5">
          <span className="w-4">
            <Mark status={status} />
          </span>
          {STATUS_TEXT[status]}
        </li>
      ))}
    </ul>
  )
}

/**
 * The names of the sources that are there and could not be read, wholly or in part. A server from before `unread` does
 * not say whether a source with an error is there, so it counts, but for Antigravity, which is never read.
 */
function unreadSources(doc: ToolCallsDocument) {
  const sources: Array<ToolCallsDocument['sources'][number] & { unread?: boolean }> = doc.sources
  return sources.filter((s) => s.unread ?? (!!s.error && s.source !== 'antigravity'))
}

/** The names of the sources not read at all, and of those of which only a part was. */
function namesByRead(sources: ToolCallsDocument['sources']) {
  const names = (partly: boolean) => sources.filter((s) => s.available === partly).map((s) => sourceName(s.source))
  return [names(false), names(true)] as const
}

/** For the header: the sources not read at all, then those of which only a part was. */
function unreadSummary(sources: ToolCallsDocument['sources']): string {
  const [none, part] = namesByRead(sources)
  return [none.length && `${none.join(', ')} unknown`, part.length && `${part.join(', ')} partly read`].filter(Boolean).join(' · ')
}

/** For an empty list: the same two, as the reason there may be calls. */
function unreadReason(sources: ToolCallsDocument['sources']): string {
  const [none, part] = namesByRead(sources)
  const said = [none.length && `${none.join(', ')} could not be read`, part.length && `${part.join(', ')} could not be fully read`].filter(Boolean).join(' and ')
  return `${said}, so there may be calls that are not shown.`
}

/** What these lanes do not cover, said plainly: stores that could not be read, and agents over the limit. */
function Notices({ doc }: { doc: ToolCallsDocument }) {
  const notes = doc.sources.filter((s) => s.error).map((s) => `${sourceName(s.source)}: ${s.available ? 'partly read' : 'not shown'}, ${s.error}`)
  if (doc.lanes_left_out > 0) notes.push(`${plural(doc.lanes_left_out, 'less recent agent')} not shown`)
  if (!notes.length) return null
  return (
    <ul aria-label="Not shown here" className="flex flex-col gap-0.5 text-[11.5px] break-words text-fg-3">
      {notes.map((note) => (
        <li key={note}>{note}</li>
      ))}
    </ul>
  )
}

/** Activity's "All agents" (`?view=agents`): one lane per agent on a shared clock, and an inspector for the picked call. */
export function AgentSwimlanes({ modes }: { modes: ReactNode }) {
  const [minutes, setMinutes] = useUrlParam('minutes', '15', WINDOWS)
  const [params] = useSearchParams()
  const patch = useUrlPatch()
  const read = useToolCalls(minutes)
  const { data: doc, error, dataUpdatedAt, fetchStatus, refetch } = read
  const laneId = params.get('lane')
  const callId = params.get('call')
  const lane = doc?.lanes.find((l) => l.id === laneId) ?? null
  const calls = doc?.lanes.flatMap((l) => l.calls) ?? []
  const failed = calls.filter((c) => c.status === 'error').length
  const close = () => patch({ lane: null, call: null })
  const age = useReadingOld(dataUpdatedAt, { paused: fetchStatus === 'paused' })
  const unread = doc ? unreadSources(doc) : []
  // An empty reading that failed, is old, is paused or left a source unread does not say there are no calls.
  const unknown = !!doc && doc.lanes.length === 0 && (!!error || age.old || unread.length > 0)

  let body: ReactNode
  if (!doc) {
    // keyed by the window: one window's error is not another's
    body = (
      <FirstRead
        key={minutes}
        read={read}
        what="tool calls"
        label="Reading the agents' tool calls…"
        failure={(failed) =>
          failed instanceof ApiError && failed.status === 404 ? (
            <EmptyState icon={Unplug} tone="warn" title="Tool calls are not available on this Console server" detail="It does not have this route yet. The steps of a chat still work." />
          ) : undefined
        }
      />
    )
  } else {
    body = (
      <>
        <Freshness
          at={new Date(doc.now * 1000).toISOString()}
          received={dataUpdatedAt}
          failed={!!error}
          paused={fetchStatus === 'paused'}
          old={age.old}
          onRetry={() => refetch(KEEP_READING)}
        />
        {unknown ? (
          <EmptyState
            icon={Waypoints}
            tone="warn"
            title="Tool calls unknown"
            detail={
              error
                ? 'The last reading had none, but it could not be refreshed.'
                : age.old
                  ? 'The last reading had none, and it is old.'
                  : unreadReason(unread)
            }
          />
        ) : doc.lanes.length === 0 ? (
          <EmptyState icon={Waypoints} title={`No tool calls in the last ${doc.minutes} minutes`} detail="When an agent runs a command, reads a file or uses any other tool, it gets a lane here." />
        ) : (
          <div>
            <Axis minutes={doc.minutes} />
            <ul aria-label="Agents">
              {doc.lanes.map((l) => (
                <LaneRow key={l.id} lane={l} doc={doc} selected={l.id === laneId ? callId : null} onSelect={(call) => patch({ lane: l.id, call })} />
              ))}
            </ul>
          </div>
        )}
        <Notices doc={doc} />
      </>
    )
  }

  return (
    <section
      aria-label="Activity view"
      className="flex size-full flex-col"
      onKeyDown={(e) => {
        if (e.key === 'Escape' && callId) close()
      }}
    >
      <header className="flex flex-wrap items-center gap-3 border-b border-line px-5 py-2.5">
        <h1 className="text-[14px] font-semibold tracking-[-0.01em] text-fg">Tool calls</h1>
        {modes}
        {doc && !unknown && (
          <span data-testid="lanes-summary" className="text-[12px] text-fg-3">
            {plural(doc.lanes.length, 'agent')} · {plural(calls.length, 'call')}
            {/* with a source unread, "0 failed" would be an all-clear nobody can give */}
            {(failed > 0 || unread.length === 0) && ` · ${failed} failed`}
            {unread.length > 0 && ` · ${unreadSummary(unread)}`}
          </span>
        )}
        <div className="ml-auto flex flex-wrap items-center gap-4">
          <Legend />
          <Tabs size="sm" label="Time window" value={minutes} onChange={setMinutes} items={WINDOWS.map((w) => ({ key: w, label: `${w} min` }))} />
        </div>
      </header>
      <div className="flex min-h-0 flex-1">
        <div className="flex min-w-0 flex-1 flex-col gap-3 overflow-y-auto px-5 py-4">{body}</div>
        {laneId && callId && (
          <CallInspector key={`${laneId} ${callId}`} laneId={laneId} callId={callId} lane={lane} call={lane?.calls.find((c) => c.id === callId) ?? null} onClose={close} />
        )}
      </div>
    </section>
  )
}
