/**
 * The Office's other two tabs: the org chart (a nested, keyboard-friendly list under the CEO, the Board apart) and
 * the former staff (everyone who was let go, with the date and the reason).
 */
import { useId, useMemo } from 'react'
import { UserX } from 'lucide-react'
import type { Alumnus, Office, StaffMember, StaffTier, Vacancy } from '../../api/types'
import { cn } from '../../lib/cn'
import { absoluteTime, parseTs } from '../../lib/time'
import { EmptyState } from '../ui/EmptyState'
import { buildOrg, matchesSearch, reviewsUnread, staffWords, statusColor, vacancyLabel, type OrgNode } from './office'

interface OrgHandlers {
  onOpenStaff: (s: StaffMember) => void
  onOpenVacancy: (v: Vacancy) => void
}

const TIER_RANK: Record<StaffTier, number> = { board: 0, management: 1, middle: 2, employee: 3 }

function nodeTier(n: OrgNode): StaffTier {
  return (n.staff?.tier ?? n.vacancy?.tier ?? 'employee') as StaffTier
}

function PersonButton({ staff, unread, roomName, needle, onOpen }: { staff: StaffMember; unread: boolean;roomName: string; needle: string; onOpen: () => void }) {
  const dim = !matchesSearch(staff, needle)
  return (
    <button
      type="button"
      data-testid="org-person"
      onClick={onOpen}
      aria-label={`${staff.name}, ${staff.title}, ${roomName}: ${staffWords(staff, unread)}`}
      className={cn(
        'my-0.5 inline-flex max-w-full flex-wrap items-center gap-2 rounded-md border border-transparent px-2 py-1 text-left transition-colors duration-150 hover:border-line-strong hover:bg-tint/[0.04]',
        dim && 'opacity-35',
      )}
    >
      <span aria-hidden className={cn('size-2 shrink-0 rounded-full', staff.status === 'working' && 'anim-pulse')} style={{ background: statusColor(staff.status) }} />
      <span className="shrink-0 text-[12.5px] font-medium text-fg">{staff.name}</span>
      <span className="min-w-0 text-[12px] text-fg-3">
        {staff.title}, {roomName}
      </span>
      {staff.status !== 'idle' && <span className="shrink-0 text-[11px] text-fg-2">{staffWords(staff, unread).replace(/^./, (c) => c.toUpperCase())}</span>}
    </button>
  )
}

function VacancyButton({ vacancy, roomName, onOpen }: { vacancy: Vacancy; roomName: string; onOpen: () => void }) {
  return (
    <button
      type="button"
      data-testid="org-vacancy"
      onClick={onOpen}
      aria-label={vacancyLabel(vacancy)}
      className="my-0.5 inline-flex max-w-full items-center gap-2 rounded-md border border-dashed border-tint/20 px-2 py-1 text-left transition-colors duration-150 hover:border-accent/50 hover:bg-tint/[0.03]"
    >
      <span aria-hidden className="size-2 shrink-0 rounded-full border border-dashed border-fg-3" />
      <span className="text-[12.5px] font-medium text-fg-2">Vacant: {vacancy.title}</span>
      <span className="min-w-0 text-[12px] text-fg-4">{roomName}</span>
    </button>
  )
}

function OrgItem({ node, unread, roomName, sortNodes, needle, handlers }: { node: OrgNode; unread: boolean;roomName: (id: string) => string; sortNodes: (nodes: OrgNode[]) => OrgNode[]; needle: string; handlers: OrgHandlers }) {
  const children = sortNodes(node.children)
  const s = node.staff
  const v = node.vacancy
  return (
    <li data-testid="org-node" data-slug={s?.slug} data-seat={node.seat}>
      {s ? (
        <PersonButton staff={s} unread={unread} roomName={roomName(s.room)} needle={needle} onOpen={() => handlers.onOpenStaff(s)} />
      ) : v ? (
        <VacancyButton vacancy={v} roomName={roomName(v.room)} onOpen={() => handlers.onOpenVacancy(v)} />
      ) : null}
      {children.length > 0 && (
        <ul aria-label={`Reports to ${s?.name ?? (v ? `the vacant ${v.title} seat` : node.seat)}`}>
          {children.map((c) => (
            <OrgItem key={c.key} node={c} unread={unread} roomName={roomName} sortNodes={sortNodes} needle={needle} handlers={handlers} />
          ))}
        </ul>
      )}
    </li>
  )
}

export function OrgChart({ office, needle, onOpenStaff, onOpenVacancy }: { office: Office; needle: string } & OrgHandlers) {
  const org = useMemo(() => buildOrg(office), [office])
  const treeTitle = useId()
  const boardTitle = useId()
  const handlers = { onOpenStaff, onOpenVacancy }
  const unread = reviewsUnread(office)
  const roomIndex = new Map(office.rooms.map((r, i) => [r.id, i]))
  const roomName = (id: string) => office.rooms.find((r) => r.id === id)?.name ?? id
  const staffIndex = new Map(office.staff.map((s, i) => [s.slug, i]))
  // Chief of Staff first, then the divisions in floor order; under a person, staff before empty seats, seniors first.
  const sortNodes = (nodes: OrgNode[]) =>
    [...nodes].sort((a, b) => {
      const prof = Number(b.staff?.agent_kind === 'profile') - Number(a.staff?.agent_kind === 'profile')
      if (prof) return prof
      const room = (roomIndex.get(a.staff?.room ?? a.vacancy?.room ?? '') ?? 99) - (roomIndex.get(b.staff?.room ?? b.vacancy?.room ?? '') ?? 99)
      if (room) return room
      const tier = TIER_RANK[nodeTier(a)] - TIER_RANK[nodeTier(b)]
      if (tier) return tier
      const vacant = Number(!!a.vacancy) - Number(!!b.vacancy)
      if (vacant) return vacant
      return (staffIndex.get(a.staff?.slug ?? '') ?? 999) - (staffIndex.get(b.staff?.slug ?? '') ?? 999)
    })
  const chairSlug = office.rooms.find((r) => r.kind === 'boardroom')?.head ?? null
  const board = [...org.board].sort((a, b) => Number(b.slug === chairSlug) - Number(a.slug === chairSlug))

  return (
    <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_340px]" data-testid="org-chart">
      <section aria-labelledby={treeTitle} className="glass rounded-panel px-4 py-3">
        <h2 id={treeTitle} className="mb-2 text-[13px] font-semibold text-fg">
          Who reports to whom
        </h2>
        <ul className="office-org" aria-label="Org chart">
          <li data-testid="org-ceo">
            <div className="inline-flex items-center gap-2 rounded-md border border-[var(--office-ceo-border)] bg-[var(--office-ceo-bg)] px-2.5 py-1">
              <span className="text-[12.5px] font-semibold text-[var(--office-ceo-text)]">CEO (you)</span>
              {office.company?.name && <span className="text-[12px] text-fg-3">{office.company.name}</span>}
            </div>
            {org.top.length > 0 && (
              <ul aria-label="Reports to the CEO">
                {sortNodes(org.top).map((n) => (
                  <OrgItem key={n.key} node={n} unread={unread} roomName={roomName} sortNodes={sortNodes} needle={needle} handlers={handlers} />
                ))}
              </ul>
            )}
          </li>
        </ul>
      </section>
      <section aria-labelledby={boardTitle} className="glass rounded-panel px-4 py-3" data-testid="org-board">
        <h2 id={boardTitle} className="text-[13px] font-semibold text-fg">
          Board of Directors (advises the CEO)
        </h2>
        <p className="mt-0.5 mb-2 text-[12px] text-fg-3">They give advice; nobody reports to them.</p>
        {board.length || org.boardVacancies.length ? (
          <ul className="flex flex-col">
            {board.map((s) => (
              <li key={s.slug} data-testid="org-node" data-slug={s.slug}>
                <PersonButton staff={s} unread={unread} roomName={roomName(s.room)} needle={needle} onOpen={() => onOpenStaff(s)} />
              </li>
            ))}
            {org.boardVacancies.map((v) => (
              <li key={v.seat} data-testid="org-node" data-seat={v.seat}>
                <VacancyButton vacancy={v} roomName={roomName(v.room)} onOpen={() => onOpenVacancy(v)} />
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-[12px] text-fg-3">The company has no board.</p>
        )}
      </section>
    </div>
  )
}

export function FormerStaff({ alumni }: { alumni: Alumnus[] }) {
  const sorted = useMemo(() => [...alumni].sort((a, b) => (parseTs(b.left_at) ?? 0) - (parseTs(a.left_at) ?? 0)), [alumni])
  if (!sorted.length) {
    return <EmptyState icon={UserX} title="Nobody has been let go." detail="When you fire someone, they are listed here with the date and your reason." />
  }
  return (
    <section aria-label="Former staff" className="max-w-[760px]">
      <p className="mb-3 text-[12.5px] leading-relaxed text-fg-2">
        People who left the company. Their personas wait in the former-staff folder, so your Chief of Staff can hire them back if you ask.
      </p>
      <ul className="flex flex-col gap-2" data-testid="alumni-list">
        {sorted.map((a) => (
          <li key={`${a.slug}-${a.left_at ?? ''}`} data-testid="alumnus" className="glass rounded-card px-4 py-3">
            <p className="flex flex-wrap items-baseline gap-x-2">
              <span className="text-[13.5px] font-semibold text-fg">{a.name}</span>
              <span className="text-[12.5px] text-fg-3">{a.title}</span>
            </p>
            <dl className="mt-1.5 grid grid-cols-[max-content_1fr] gap-x-4 gap-y-0.5 text-[12.5px]">
              <dt className="text-fg-3">Left</dt>
              <dd className="text-fg-2">{a.left_at ? absoluteTime(a.left_at) : 'Date not recorded'}</dd>
              <dt className="text-fg-3">Reason</dt>
              <dd className="text-fg-2">{a.reason || 'No reason was recorded.'}</dd>
              <dt className="text-fg-3">Persona file</dt>
              <dd className="font-mono text-[11.5px] text-fg-2">{a.agent_file}</dd>
            </dl>
          </li>
        ))}
      </ul>
    </section>
  )
}
