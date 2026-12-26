import { NavLink } from 'react-router'
import { Activity, Bot, Building2, Gauge, Kanban, LayoutGrid, MessageSquare, Radar, Waypoints, type LucideIcon } from 'lucide-react'
import { cn } from '../../lib/cn'
import { useRunSignal, type RunSignal } from '../chat/chatState'

export interface NavItem {
  to: string
  label: string
  icon: LucideIcon
  key: string
}

export const NAV_ITEMS: NavItem[] = [
  { to: '/map', label: 'Map', icon: Radar, key: '1' },
  { to: '/projects', label: 'Projects', icon: LayoutGrid, key: '2' },
  { to: '/agents', label: 'Agents', icon: Bot, key: '3' },
  // The Office sits beside Agents (its people are the agents at work) but takes the next free key, 9, so the keys
  // the operator already knows keep their meaning.
  { to: '/office', label: 'Office', icon: Building2, key: '9' },
  { to: '/board', label: 'Board', icon: Kanban, key: '4' },
  { to: '/chat', label: 'Chat', icon: MessageSquare, key: '5' },
  { to: '/usage', label: 'Usage', icon: Gauge, key: '6' },
  // New views go at the end so the keys the operator already knows keep their meaning.
  { to: '/lanes', label: 'Lanes', icon: Waypoints, key: '7' },
  { to: '/activity', label: 'Activity', icon: Activity, key: '8' },
]

/** The views that show the orchestrator's turns: they carry the rail's working dot. */
const RUN_VIEWS = new Set(['/chat', '/activity'])

const SIGNAL_TEXT: Record<RunSignal, string> = { working: 'working', approval: 'waiting for your approval' }

export function LeftRail({ attention = 0 }: { attention?: number }) {
  const signal = useRunSignal()
  return (
    <nav aria-label="Primary" className="flex h-full w-[64px] shrink-0 flex-col items-center border-r border-line bg-panel/80 py-2">
      <div className="mb-2 flex size-10 items-center justify-center" aria-hidden>
        <span className="relative flex size-7 items-center justify-center rounded-full border border-accent/40 bg-accent/10">
          <Activity className="size-3.5 text-accent-strong" />
          <span className="absolute -top-0.5 -right-0.5 size-2 rounded-full bg-active anim-pulse" />
        </span>
      </div>
      <ul className="flex w-full flex-col items-center gap-1 px-1.5">
        {NAV_ITEMS.map(({ to, label, icon: Icon, key }) => {
          const dot = RUN_VIEWS.has(to) ? signal : null
          return (
            <li key={to} className="w-full">
              <NavLink
                to={to}
                aria-label={`${label} (press ${key})${dot ? `, ${SIGNAL_TEXT[dot]}` : ''}`}
                title={`${label} · ${key}`}
                className={({ isActive }) =>
                  cn(
                    'group relative flex w-full flex-col items-center gap-0.5 rounded-lg px-1 py-1.5 text-[10.5px] font-medium transition-colors duration-150',
                    isActive ? 'bg-accent-soft text-fg' : 'text-fg-3 hover:bg-white/[0.04] hover:text-fg-2',
                  )
                }
              >
                {({ isActive }) => (
                  <>
                    <span
                      aria-hidden
                      className={cn(
                        'absolute top-1/2 -left-1.5 h-5 w-[3px] -translate-y-1/2 rounded-full bg-accent transition-opacity duration-150',
                        isActive ? 'opacity-100' : 'opacity-0',
                      )}
                    />
                    <span className="relative">
                      <Icon className={cn('size-[18px]', isActive ? 'text-accent-strong' : '')} aria-hidden />
                      {label === 'Board' && attention > 0 && (
                        <span
                          aria-label={`${attention} blocked`}
                          className="absolute -top-1.5 -right-2 rounded-full bg-attention px-1 font-mono text-[9px] leading-[14px] text-white"
                        >
                          {attention}
                        </span>
                      )}
                      {dot && (
                        <span
                          data-testid="rail-run-dot"
                          data-tone={dot}
                          title={dot === 'approval' ? 'Waiting for your approval' : 'Working'}
                          className={cn(
                            'absolute -top-0.5 -right-1 size-2 rounded-full ring-2 ring-panel',
                            dot === 'approval' ? 'bg-unranked' : 'bg-accent anim-pulse',
                          )}
                        />
                      )}
                    </span>
                    <span>{label}</span>
                  </>
                )}
              </NavLink>
            </li>
          )
        })}
      </ul>
      <div className="mt-auto flex flex-col items-center gap-1 pb-1 text-[9.5px] text-fg-4" aria-hidden>
        <span className="font-mono">1–{NAV_ITEMS.length}</span>
        <span>views</span>
      </div>
    </nav>
  )
}
