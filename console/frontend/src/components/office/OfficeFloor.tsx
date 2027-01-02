/**
 * The Office floor: a top-down plan drawn with DOM, CSS and inline SVG. Rooms come from the API in its order and
 * wrap like a building's wings (flex-wrap, so the Tab order follows the rooms); each person sits at a desk posed by
 * status, paused people sit on the breakroom sofa, vacant seats are dashed desks, agent panes the CEO started
 * himself sit in their project's room ("started by you"), and other live agents that are not on staff wait in the
 * lobby. The Chief of Staff's own Hermes panes are her conversations, on her card.
 */
import { useId, useMemo, useState, type CSSProperties } from 'react'
import { Check, Flag, Info, Pause, Star } from 'lucide-react'
import { usePortfolio } from '../../api/queries'
import type { Office, OfficeEvent, StaffMember, Vacancy, Visitor } from '../../api/types'
import { cn } from '../../lib/cn'
import { parseTs } from '../../lib/time'
import { CoffeeMachine, EmptyDesk, ExecutiveDesk, Figure, Plant, VisitorFigure, type Setting } from './Figure'
import {
  bubbleLabel,
  canShowInHerdr,
  chiefOfStaff,
  desksPerRow,
  eventTime,
  lobbyVisitors,
  matchesSearch,
  paneStateText,
  planFloor,
  reviewText,
  reviewsUnread,
  roomColour,
  roomVisitors,
  shownActivity,
  staffLabel,
  startedByText,
  statusColor,
  vacancyLabel,
  visitorTitle,
  waitingLine,
  type RoomPlan,
} from './office'
import { ShowInHerdrButton } from './ShowInHerdr'

export interface FloorHandlers {
  onOpenStaff: (s: StaffMember) => void
  onOpenVacancy: (v: Vacancy) => void
  onOpenApproval: (s: StaffMember) => void
}

/** The thought bubble shown over a person on hover or keyboard focus. */
function captionFor(s: StaffMember, unread: boolean): string | null {
  switch (s.status) {
    case 'done': {
      const review = reviewText(s.job, unread) ?? 'Finished, waiting for review'
      return s.activity ? `${review}: ${s.activity}` : review
    }
    case 'idle':
      return s.activity ?? 'No job right now'
    case 'paused':
      return s.activity ?? 'Paused'
    default:
      return shownActivity(s)
  }
}

function Plate({ name, sub, status, isHead, className }: { name: string; sub: React.ReactNode; status?: StaffMember['status']; isHead?: boolean; className?: string }) {
  return (
    <span className={cn('office-plate', className)}>
      <span className="office-plate-name">
        {status && <span className={cn('office-dot', status === 'working' && 'anim-pulse')} style={{ background: statusColor(status) }} aria-hidden />}
        {isHead && <Star className="office-head-star" aria-hidden />}
        <span className="office-plate-text">{name}</span>
      </span>
      <span className="office-plate-sub">{sub}</span>
    </span>
  )
}

function Seat({ staff, unread, colour, setting, isHead, dim, handlers }: { staff: StaffMember; unread: boolean;colour: string; setting: Setting; isHead: boolean; dim: boolean; handlers: FloorHandlers }) {
  const { status } = staff
  const caption = captionFor(staff, unread)
  const waiting = waitingLine(staff, unread)
  const nextId = useId()
  const sub = waiting ? (
    <span id={nextId} data-testid="office-next" data-late={waiting.late ? 'true' : undefined} style={waiting.late ? { color: 'var(--color-unranked)', fontWeight: 600 } : undefined}>
      {waiting.text}
    </span>
  ) : status === 'unknown' ? (
    'State unknown'
  ) : (
    staff.title
  )
  return (
    <div className="office-seat" data-testid="office-seat" data-slug={staff.slug} data-status={status} data-dim={dim ? 'true' : undefined} style={{ '--room': colour } as CSSProperties}>
      <button type="button" className="office-seat-btn" data-testid="office-character" aria-label={staffLabel(staff, unread)} aria-describedby={waiting ? nextId : undefined} onClick={() => handlers.onOpenStaff(staff)}>
        <span className="office-scene">
          <span className="office-glow" aria-hidden />
          <Figure slug={staff.slug} name={staff.name} status={status} colour={colour} setting={setting} />
          {status === 'done' && (
            <span className="office-bubble office-bubble-done" aria-hidden>
              <Check className="size-3" strokeWidth={3.2} />
            </span>
          )}
          {status === 'paused' && (
            <span className="office-bubble office-bubble-paused" aria-hidden>
              <Pause className="size-2.5" strokeWidth={3} />
            </span>
          )}
          {caption && (
            <span className="office-caption" aria-hidden>
              {caption}
            </span>
          )}
        </span>
        <Plate name={staff.name} sub={sub} status={status} isHead={isHead} />
      </button>
      {status === 'blocked' && (
        <button type="button" className="office-bubble office-bubble-blocked" data-testid="office-bubble" aria-label={bubbleLabel(staff)} title="Needs you: click to see what" onClick={() => handlers.onOpenApproval(staff)}>
          !
        </button>
      )}
    </div>
  )
}

/** A paused person's own desk while they sit in the breakroom: their things stay, the plate says Paused. */
function PausedDesk({ staff, colour, setting }: { staff: StaffMember; colour: string; setting: Setting }) {
  return (
    <div className="office-seat is-away" data-testid="office-paused-desk" data-slug={staff.slug} role="img" aria-label={`${staff.name}'s desk: paused, in the breakroom`} style={{ '--room': colour } as CSSProperties}>
      <span className="office-scene">
        <EmptyDesk slug={staff.slug} setting={setting} />
      </span>
      <Plate name={staff.name} sub="Paused" className="office-plate-paused" />
    </div>
  )
}

function VacantDesk({ vacancy, colour, setting, onOpen }: { vacancy: Vacancy; colour: string; setting: Setting; onOpen: () => void }) {
  return (
    <div className="office-seat is-vacant" data-testid="office-vacancy" data-seat={vacancy.seat} style={{ '--room': colour } as CSSProperties}>
      <button type="button" className="office-seat-btn" aria-label={vacancyLabel(vacancy)} onClick={onOpen}>
        <span className="office-scene">
          <EmptyDesk setting={setting} />
        </span>
        <span className="office-plate">
          <span className="office-plate-name">
            <span className="office-plate-text">{'Vacant: '}</span>
          </span>
          <span className="office-plate-sub">{vacancy.title}</span>
        </span>
      </button>
    </div>
  )
}

function CeoDesk({ company }: { company: string | null }) {
  return (
    <div className="office-seat office-seat-wide" data-testid="office-ceo-desk" role="img" aria-label="Your desk: CEO (you)">
      <span className="office-scene">
        <ExecutiveDesk />
      </span>
      <Plate name="CEO (you)" sub={company ?? 'Office of the CEO'} className="office-plate-ceo" />
    </div>
  )
}

interface RoomProps {
  plan: RoomPlan
  hasBreakroom: boolean
  needle: string
  company: string | null
  projectName: (slug: string) => string
  handlers: FloorHandlers
  /** Verdicts may be missing (reviewsUnread). */
  unread: boolean
  /** Agent panes the CEO started himself for this room's projects. */
  guests: Visitor[]
  /** Show in Herdr is disabled: the office could not be refreshed. */
  actionsOff: boolean
}

/** An agent pane the CEO opened himself, seated in its project's room. */
function RoomVisitors({ visitors, projectName, actionsOff }: { visitors: Visitor[]; projectName: (slug: string) => string; actionsOff: boolean }) {
  if (!visitors.length) return null
  return (
    <ul className="office-room-visitors" aria-label="Started by you">
      {visitors.map((v) => {
        const title = visitorTitle(v)
        return (
          <li key={v.id} data-testid="office-room-visitor" className="office-visitor office-room-visitor" title={v.activity ?? undefined}>
            <VisitorFigure id={v.id} />
            <span className="min-w-0">
              <span className="office-visitor-label">{title}</span>
              <span className="office-visitor-state">
                <span className={cn('office-dot', v.state === 'working' && 'anim-pulse')} style={{ background: statusColor(v.state === 'blocked' ? 'blocked' : v.state) }} aria-hidden />
                Started by you · {paneStateText(v.state)}
                {v.project ? ` · ${projectName(v.project)}` : ''}
              </span>
              {v.activity && <span className="office-visitor-activity">{v.activity}</span>}
              {canShowInHerdr(v) && <ShowInHerdrButton terminal={v.terminal!} what={title} disabled={actionsOff} />}
            </span>
          </li>
        )
      })}
    </ul>
  )
}

const SHOWN_PROJECTS = 3

function RoomFooter({ plan, projectName }: { plan: RoomPlan; projectName: (slug: string) => string }) {
  const [open, setOpen] = useState(false)
  const listId = useId()
  const { projects, serves_all } = plan.room
  if (!projects.length && !serves_all) return null
  const shown = open ? projects : projects.slice(0, SHOWN_PROJECTS)
  const hidden = projects.length - shown.length
  return (
    <footer className="office-room-foot">
      {serves_all && <span className="office-serves">Works for the whole company</span>}
      {projects.length > 0 && (
        <div className="office-projects">
          <ul id={listId} aria-label={`${plan.room.name} projects`} className="contents">
            {shown.map((p) => (
              <li key={p} className="office-project" title={p}>
                {projectName(p)}
              </li>
            ))}
          </ul>
          {projects.length > SHOWN_PROJECTS && (
            <button type="button" className="office-projects-toggle" aria-expanded={open} aria-controls={listId} onClick={() => setOpen((o) => !o)}>
              {open ? 'Show fewer' : `+${hidden} more`}
            </button>
          )}
        </div>
      )}
    </footer>
  )
}

function seatsFor(plan: RoomPlan, setting: Setting, hasBreakroom: boolean, needle: string, colour: string, handlers: FloorHandlers, unread: boolean) {
  const headSlug = plan.room.head
  return [
    ...plan.staff.map((s) =>
      s.status === 'paused' && hasBreakroom ? (
        <PausedDesk key={s.slug} staff={s} colour={colour} setting={setting} />
      ) : (
        <Seat key={s.slug} staff={s} unread={unread} colour={colour} setting={setting} isHead={s.slug === headSlug} dim={!matchesSearch(s, needle)} handlers={handlers} />
      ),
    ),
    ...plan.vacancies.map((v) => <VacantDesk key={`vacant-${v.seat}`} vacancy={v} colour={colour} setting={setting} onOpen={() => handlers.onOpenVacancy(v)} />),
  ]
}

/** Seats behind one long table or on one sofa: office.css draws the table top or the cushion over their laps. */
function Bench({ kind, children }: { kind: 'table' | 'sofa'; children: React.ReactNode }) {
  return (
    <div className={cn('office-bench', kind === 'table' ? 'office-bench-table' : 'office-bench-sofa')}>
      <div className="office-bench-seats">{children}</div>
    </div>
  )
}

/** A free place on the sofa (keeps the sofa drawn when few or nobody are on a break). */
function SofaSpot() {
  return (
    <div className="office-seat office-spot" aria-hidden="true">
      <span className="office-scene">
        <EmptyDesk setting="sofa" />
      </span>
      <span className="office-plate" />
    </div>
  )
}

const SEAT_PITCH = 134
const ROOM_PAD = 34

function roomBasis(plan: RoomPlan): number {
  const n = plan.staff.length + plan.vacancies.length
  switch (plan.room.kind) {
    case 'boardroom':
      return Math.max(2, n) * 140 + 60
    case 'office':
      return 2 * SEAT_PITCH + desksPerRow(Math.max(1, n)) * SEAT_PITCH + ROOM_PAD
    case 'breakroom':
      return 130 + Math.max(2, plan.guests.length) * 140 + ROOM_PAD
    default:
      return Math.max(2, desksPerRow(n)) * SEAT_PITCH - 10 + ROOM_PAD
  }
}

function Room({ plan, hasBreakroom, needle, company, projectName, handlers, unread, guests, actionsOff }: RoomProps) {
  const { room } = plan
  const colour = roomColour(room.id)
  const nameId = useId()
  const tipId = useId()
  const [tipOpen, setTipOpen] = useState(false)
  const basis = roomBasis(plan)
  const headLine = plan.head ? `Led by ${plan.head.name}` : plan.headVacancy ? `Led by: vacant seat (${plan.headVacancy.title})` : room.head_seat ? 'Led by: vacant seat' : null

  let body: React.ReactNode
  if (room.kind === 'boardroom') {
    body = <Bench kind="table">{seatsFor(plan, 'table', hasBreakroom, needle, colour, handlers, unread)}</Bench>
  } else if (room.kind === 'breakroom') {
    const guests = plan.guests
    body = (
      <div className="office-breakroom">
        <CoffeeMachine />
        <div className="office-breakroom-sofa">
          <Bench kind="sofa">
            {guests.map((s) => (
              <Seat key={s.slug} staff={s} unread={unread} colour={roomColour(s.room)} setting="sofa" isHead={false} dim={!matchesSearch(s, needle)} handlers={handlers} />
            ))}
            {Array.from({ length: Math.max(0, 2 - guests.length) }, (_, i) => (
              <SofaSpot key={`spot-${i}`} />
            ))}
          </Bench>
          {guests.length === 0 && <p className="office-quiet">Nobody is on a break.</p>}
        </div>
        <Plant />
      </div>
    )
  } else {
    body = (
      <div className="office-desks">
        {room.kind === 'office' && <CeoDesk company={company} />}
        {seatsFor(plan, 'desk', hasBreakroom, needle, colour, handlers, unread)}
      </div>
    )
  }

  return (
    <section
      aria-labelledby={nameId}
      data-testid="office-room"
      data-room={room.id}
      data-kind={room.kind}
      className="office-room"
      style={{ '--room': colour, flexGrow: basis, flexBasis: `${basis}px` } as CSSProperties}
    >
      <header className="office-sign">
        <span className="office-sign-bar" aria-hidden />
        <div className="min-w-0">
          <div className="flex items-center gap-1">
            <h2 id={nameId} className="office-room-name">
              {room.name}
            </h2>
            {room.description && (
              <button type="button" className="office-info" aria-label={`About ${room.name}`} aria-describedby={tipId} aria-expanded={tipOpen} onClick={() => setTipOpen((o) => !o)}>
                <Info className="size-3" aria-hidden />
              </button>
            )}
          </div>
          {headLine && <p className="office-room-head">{headLine}</p>}
        </div>
        {room.description && (
          <p id={tipId} role="tooltip" className="office-tip" data-open={tipOpen ? 'true' : undefined}>
            {room.description}
          </p>
        )}
      </header>
      <div className="office-room-body">
        {body}
        <RoomVisitors visitors={guests} projectName={projectName} actionsOff={actionsOff} />
      </div>
      <RoomFooter plan={plan} projectName={projectName} />
    </section>
  )
}

const VISITOR_STATE: Record<string, string> = {
  working: 'working',
  blocked: 'waiting for someone',
  done: 'done',
  idle: 'idle',
  error: 'stopped with a problem',
  unknown: 'no status',
}

const VISITOR_SOURCE: Record<string, string> = { herdr: 'Terminal', hermes: 'Hermes', claude_code: 'Claude Code', codex: 'Codex', antigravity: 'Antigravity' }

function Lobby({ visitors, office, actionsOff }: { visitors: Visitor[]; office: Office; actionsOff: boolean }) {
  const chief = chiefOfStaff(office)
  const nameId = useId()
  return (
    <section aria-labelledby={nameId} data-testid="office-lobby" className="office-room office-lobby" style={{ '--room': 'var(--office-room-lobby)' } as CSSProperties}>
      <header className="office-sign">
        <span className="office-sign-bar" aria-hidden />
        <div className="min-w-0">
          <h2 id={nameId} className="office-room-name">
            Lobby
          </h2>
          <p className="office-room-head">Visitors: agents at work right now who are not on staff</p>
        </div>
      </header>
      <div className="office-lobby-floor">
        <div className="office-reception" aria-hidden>
          <Plant className="office-prop office-prop-small" />
          <span className="office-reception-desk">Reception</span>
        </div>
        {visitors.length ? (
          <ul className="office-visitors" aria-label="Visitors">
            {visitors.map((v) => {
              const state = VISITOR_STATE[v.state] ?? v.state
              const title = visitorTitle(v)
              const by = startedByText(v, chief)
              return (
                <li key={`${v.source}-${v.id}`} data-testid="office-visitor" className="office-visitor" title={v.activity ?? undefined}>
                  <VisitorFigure id={v.id} />
                  <span className="min-w-0">
                    <span className="office-visitor-label">{title}</span>
                    <span className="office-visitor-state">
                      <span className={cn('office-dot', v.state === 'working' && 'anim-pulse')} style={{ background: statusColor(v.state === 'blocked' ? 'blocked' : v.state) }} aria-hidden />
                      {by ? `${by}, ${state}` : `${VISITOR_SOURCE[v.source] ?? v.source}, ${state}`}
                    </span>
                    {v.activity && <span className="office-visitor-activity">{v.activity}</span>}
                    {canShowInHerdr(v) && <ShowInHerdrButton terminal={v.terminal!} what={title} disabled={actionsOff} />}
                  </span>
                </li>
              )
            })}
          </ul>
        ) : (
          <p className="office-quiet">No visitors right now.</p>
        )}
      </div>
    </section>
  )
}

export function OfficeFloor({ office, needle, handlers, actionsOff }: { office: Office; needle: string; handlers: FloorHandlers; actionsOff: boolean }) {
  const plan = useMemo(() => planFloor(office), [office])
  const portfolio = usePortfolio()
  const names = useMemo(() => new Map((portfolio.data?.projects ?? []).map((p) => [p.slug, p.name])), [portfolio.data])
  const projectName = (slug: string) => names.get(slug) ?? slug
  return (
    <div className="office-rooms" data-testid="office-floor">
      {plan.rooms.map((rp) => (
        <Room key={rp.room.id} plan={rp} hasBreakroom={plan.hasBreakroom} needle={needle} company={office.company?.name ?? null} projectName={projectName} handlers={handlers} unread={reviewsUnread(office)} guests={roomVisitors(office, rp.room.id)} actionsOff={actionsOff} />
      ))}
      <Lobby visitors={lobbyVisitors(office)} office={office} actionsOff={actionsOff} />
    </div>
  )
}

/** What the poses mean, in one line under the header. */
export function OfficeLegend() {
  return (
    <ul className="office-legend" aria-label="What the poses mean">
      <li>
        <span className="office-dot anim-pulse" style={{ background: 'var(--color-active)' }} aria-hidden />
        Typing: working
      </li>
      <li>
        <span className="office-legend-mark is-blocked" aria-hidden>
          !
        </span>
        Hand up: waiting for you
      </li>
      <li>
        <span className="office-legend-mark is-done" aria-hidden>
          <Check className="size-2.5" strokeWidth={3.2} />
        </span>
        Leaning back: finished, waiting for the next step
      </li>
      <li>
        <Flag className="size-3 text-attention" aria-hidden />
        Red flag: stopped with a problem
      </li>
      <li>
        <span className="office-dot" style={{ background: 'var(--color-idle)' }} aria-hidden />
        Dimmed: no job right now
      </li>
      <li>
        <span className="office-legend-mark is-paused" aria-hidden>
          <Pause className="size-2" strokeWidth={3} />
        </span>
        On the sofa: paused
      </li>
      <li>
        <span className="office-legend-vacant" aria-hidden />
        Dashed desk: empty seat
      </li>
    </ul>
  )
}

/** One line of news at the bottom, newest first; it scrolls by, and stops while pointed at or focused. */
export function OfficeTicker({ events }: { events: OfficeEvent[] }) {
  const sorted = useMemo(() => [...events].sort((a, b) => (parseTs(b.at) ?? 0) - (parseTs(a.at) ?? 0)), [events])
  const items = sorted.map((e, i) => (
    <li key={`${e.at}-${i}`} className="office-ticker-item">
      <time dateTime={e.at}>{eventTime(e.at)}</time>
      <span>{e.text}</span>
    </li>
  ))
  return (
    <div className="office-ticker-bar" data-testid="office-ticker">
      <span className="office-ticker-label">Latest</span>
      {sorted.length === 0 ? (
        <span className="text-[12px] text-fg-3">Nothing has happened yet.</span>
      ) : (
        <div className="office-ticker" role="region" aria-label="Latest office news" tabIndex={0}>
          <div className="office-ticker-track" style={{ '--ticker-duration': `${Math.max(24, sorted.length * 9)}s` } as CSSProperties}>
            <ol className="office-ticker-copy" data-testid="office-ticker-list">
              {items}
            </ol>
            <ol className="office-ticker-copy" aria-hidden="true">
              {items}
            </ol>
          </div>
        </div>
      )}
    </div>
  )
}
