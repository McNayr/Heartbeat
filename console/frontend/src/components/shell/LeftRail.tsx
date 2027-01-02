import { NavLink } from 'react-router'
import { Activity, BookOpen, Bot, Gauge, Kanban, LayoutGrid, MessageSquare, Sun, type LucideIcon } from 'lucide-react'
import { cn } from '../../lib/cn'
import { MASTER_CONTROL } from '../../lib/names'
import { useRunSignal, type RunSignal } from '../chat/chatState'
import { useQueueCount } from '../chat/queueStore'

export interface NavItem {
  to: string
  label: string
  icon: LucideIcon
  key: string
}

export const NAV_ITEMS: NavItem[] = [
  // Home sits on top and takes 0, so the older keys keep their meaning.
  { to: '/', label: 'Today', icon: Sun, key: '0' },
  { to: '/projects', label: 'Projects', icon: LayoutGrid, key: '2' },
  // Team and Work took the keys of Agents and Board, which they hold now.
  { to: '/team', label: 'Team', icon: Bot, key: '3' },
  { to: '/work', label: 'Work', icon: Kanban, key: '4' },
  { to: '/chat', label: MASTER_CONTROL, icon: MessageSquare, key: '5' },
  { to: '/usage', label: 'Usage', icon: Gauge, key: '6' },
  { to: '/vault', label: 'Vault', icon: BookOpen, key: 'v' },
]

/** Keys with no rail item of their own: the map and the lanes, the chat's steps and the office floor. */
export const HIDDEN_KEYS: Pick<NavItem, 'to' | 'key'>[] = [
  { to: '/projects?pane=map', key: '1' },
  { to: '/projects?pane=lanes', key: '7' },
  { to: '/chat/steps', key: '8' },
  { to: '/team?pane=office', key: '9' },
]

/** The keys as the rail's hint prints them: runs of digits as ranges, then the rest ("1–9, v"). */
export function keyHint(keys: string[]): string {
  const runs: string[][] = []
  for (const key of [...keys].sort()) {
    const run = runs.at(-1)
    if (run && Number(key) === Number(run.at(-1)) + 1) run.push(key)
    else runs.push([key])
  }
  return runs.map((run) => (run.length > 1 ? `${run[0]}–${run.at(-1)}` : run[0])).join(', ')
}

/** The views that show the orchestrator's turns: they carry the rail's working dot. */
const RUN_VIEWS = new Set(['/chat'])

const SIGNAL_TEXT: Record<RunSignal, string> = { working: 'working', approval: 'waiting for your approval' }

/** `partial`: some cards could not be read, so `attention` is only a minimum; `unread` says what that was. */
export function LeftRail({ attention = 0, partial = false, unread = 'a card board' }: { attention?: number; partial?: boolean; unread?: string }) {
  const signal = useRunSignal()
  const queued = useQueueCount()
  const known = attention > 0 ? `at least ${attention} blocked;` : 'blocked cards unknown:'
  const unsure = partial ? `${known} ${unread} could not be read` : null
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
          const waiting = to === '/chat' ? queued : 0
          const note = label === 'Work' ? unsure : null
          return (
            <li key={to} className="w-full">
              <NavLink
                to={to}
                end={to === '/'}
                aria-label={`${label} (press ${key})${dot ? `, ${SIGNAL_TEXT[dot]}` : ''}${waiting ? `, ${waiting} queued` : ''}${note ? `, ${note}` : ''}`}
                title={`${label} · ${key}${note ? ` · ${note}` : ''}`}
                className={({ isActive }) =>
                  cn(
                    'group relative flex w-full flex-col items-center gap-0.5 rounded-lg px-1 py-1.5 text-[10.5px] font-medium transition-colors duration-150',
                    isActive ? 'bg-accent-soft text-fg' : 'text-fg-3 hover:bg-tint/[0.04] hover:text-fg-2',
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
                      {label === 'Work' && (attention > 0 || partial) && (
                        <span
                          aria-label={note ?? `${attention} blocked`}
                          className={cn(
                            'absolute -top-1.5 -right-2 rounded-full px-1 font-mono text-[9px] leading-[14px]',
                            attention > 0 ? 'bg-attention text-on-attention' : 'border border-unranked bg-panel text-unranked',
                          )}
                        >
                          {attention > 0 ? `${attention}${partial ? '+' : ''}` : '?'}
                        </span>
                      )}
                      {waiting > 0 && (
                        <span data-testid="rail-queue-count" aria-hidden className="absolute -right-2.5 -bottom-1 rounded-full bg-accent px-1 font-mono text-[9px] leading-[14px] text-on-accent">
                          {waiting}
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
                    <span className="text-center leading-tight">{label}</span>
                  </>
                )}
              </NavLink>
            </li>
          )
        })}
      </ul>
      <div className="mt-auto flex flex-col items-center gap-1 pb-1 text-[9.5px] text-fg-4" aria-hidden>
        <span className="font-mono">{keyHint([...NAV_ITEMS, ...HIDDEN_KEYS].map((item) => item.key))}</span>
        <span>views</span>
      </div>
    </nav>
  )
}
