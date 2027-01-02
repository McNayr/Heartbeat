import { Search, Wifi, WifiOff, FlaskConical } from 'lucide-react'
import { useHealth, usePortfolio } from '../../api/queries'
import type { SourceKey } from '../../api/types'
import { useLive } from '../../state/live'
import { useUi } from '../../state/ui'
import { cn } from '../../lib/cn'
import { useUiUrlSync } from '../../lib/urlState'
import { LivePill } from './LivePill'
import { AskButton } from '../ask/AskButton'
import { Kbd } from '../ui/Chip'
import { ThemeDropdown } from '../../themes/ThemeDropdown'
import { EffectsToggle } from '../../themes/fx/EffectsToggle'
import { FeedbackButton } from '../feedback/FeedbackButton'

const SOURCE_LABELS: Record<SourceKey, string> = {
  heartbeat: 'Heartbeat',
  herdr: 'Herdr',
  hermes: 'Hermes',
  claude_code: 'Claude Code',
  codex: 'Codex',
}
const SOURCE_ORDER: SourceKey[] = ['heartbeat', 'herdr', 'hermes', 'claude_code', 'codex']

export function SourceDots() {
  const health = useHealth()
  const sources = health.data?.sources
  const offline = health.isError
  return (
    <ul aria-label="Source health" className="flex items-center gap-3">
      {SOURCE_ORDER.map((key) => {
        const ok = sources?.[key] === true
        const state = offline ? 'offline' : health.data ? (ok ? 'ok' : 'down') : 'pending'
        return (
          <li
            key={key}
            data-source={key}
            data-state={state}
            title={`${SOURCE_LABELS[key]}: ${state}`}
            className="flex items-center gap-1.5 text-[11.5px] text-fg-3"
          >
            <span
              aria-hidden
              className={cn(
                'inline-block size-2 rounded-full ring-2 ring-canvas',
                state === 'ok' && 'bg-active shadow-[0_0_8px_color-mix(in_srgb,var(--color-active)_60%,transparent)]',
                state === 'down' && 'bg-attention/80',
                state === 'pending' && 'bg-fg-4',
                state === 'offline' && 'bg-fg-4 outline outline-1 outline-attention/60',
              )}
            />
            <span className={cn('sr-only min-[1800px]:not-sr-only', state === 'ok' ? 'text-fg-2' : 'text-fg-3')}>{SOURCE_LABELS[key]}</span>
            <span className="sr-only">{state}</span>
          </li>
        )
      })}
    </ul>
  )
}

export function StatusStrip() {
  const { search, setSearch, searchRef } = useUi()
  const live = useLive()
  const portfolio = usePortfolio()
  const health = useHealth()
  useUiUrlSync()

  return (
    // Its blur makes the bar a layer of its own, so the bar itself is raised for what opens from it to lie on the
    // page: over the Ask drawer (z-40), under the command palette (z-60).
    <header className="relative z-[45] flex h-[46px] shrink-0 items-center gap-4 border-b border-line bg-panel/60 px-4 backdrop-blur-md">
      <div className="flex shrink-0 items-center gap-2.5">
        <span className="text-[13px] font-semibold tracking-[-0.01em] whitespace-nowrap text-fg">Heartbeat Console</span>
        {portfolio.data && (
          <span
            title={`Workspace: ${portfolio.data.workspace}`}
            className={cn(
              'rounded-[4px] border px-1.5 font-mono text-[10px] leading-[18px]',
              portfolio.data.mode === 'NORMAL' ? 'border-line-strong text-fg-3' : 'border-unranked/40 bg-unranked/10 text-unranked',
            )}
          >
            {portfolio.data.mode}
          </span>
        )}
        {health.data?.version && <span className="hidden font-mono text-[10.5px] text-fg-4 2xl:inline">v{health.data.version}</span>}
      </div>

      <LivePill />

      <div className="hidden xl:block">
        <SourceDots />
      </div>

      <div className="ml-auto flex items-center gap-3">
        <div
          className="flex items-center gap-1.5 text-[11px] text-fg-3"
          title={live.fixtures ? 'Serving src/fixtures (VITE_USE_FIXTURES=1)' : live.connected ? 'Live events connected (SSE)' : `Polling every ${live.pollInterval / 1000}s`}
        >
          {live.fixtures ? (
            <>
              <FlaskConical className="size-3.5 text-unranked" aria-hidden />
              <span className="text-unranked">fixtures</span>
            </>
          ) : live.connected ? (
            <>
              <Wifi className="size-3.5 text-active" aria-hidden />
              <span>live</span>
            </>
          ) : (
            <>
              <WifiOff className="size-3.5" aria-hidden />
              <span>poll {live.pollInterval / 1000}s</span>
            </>
          )}
        </div>

        <AskButton />
        <FeedbackButton />
        <ThemeDropdown />
        <EffectsToggle />

        <label className="relative flex items-center">
          <Search className="pointer-events-none absolute left-2 size-3.5 text-fg-3" aria-hidden />
          <input
            ref={searchRef}
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Escape') {
                setSearch('')
                ;(e.target as HTMLInputElement).blur()
              }
            }}
            placeholder="Search projects, agents, tasks"
            aria-label="Search"
            aria-keyshortcuts="/"
            className="h-[30px] w-[120px] rounded-md border border-line bg-tint/[0.03] pr-8 pl-7 text-[12.5px] text-fg placeholder:text-fg-4 transition-[width,border-color] duration-200 focus:border-accent/60 focus:outline-none xl:w-[200px] 2xl:w-[240px] 2xl:focus:w-[280px]"
          />
          <Kbd className="pointer-events-none absolute right-1.5">/</Kbd>
        </label>
      </div>
    </header>
  )
}
