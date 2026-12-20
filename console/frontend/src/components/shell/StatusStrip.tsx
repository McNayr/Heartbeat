import { Search, Wifi, WifiOff, FlaskConical } from 'lucide-react'
import { useHealth, usePortfolio } from '../../api/queries'
import type { SourceKey } from '../../api/types'
import { useLive } from '../../state/live'
import { useUi } from '../../state/ui'
import { cn } from '../../lib/cn'
import { Kbd } from '../ui/Chip'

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
                state === 'ok' && 'bg-active shadow-[0_0_8px_rgba(52,211,153,0.6)]',
                state === 'down' && 'bg-attention/80',
                state === 'pending' && 'bg-fg-4',
                state === 'offline' && 'bg-fg-4 outline outline-1 outline-attention/60',
              )}
            />
            <span className={cn('hidden lg:inline', state === 'ok' ? 'text-fg-2' : 'text-fg-3')}>{SOURCE_LABELS[key]}</span>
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

  return (
    <header className="flex h-[46px] shrink-0 items-center gap-4 border-b border-line bg-panel/60 px-4 backdrop-blur-md">
      <div className="flex min-w-0 items-center gap-2.5">
        <span className="text-[13px] font-semibold tracking-[-0.01em] text-fg">Heartbeat Console</span>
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
        {health.data?.version && <span className="hidden font-mono text-[10.5px] text-fg-4 xl:inline">v{health.data.version}</span>}
      </div>

      <div className="hidden md:block">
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
            className="h-[30px] w-[200px] rounded-md border border-line bg-white/[0.03] pr-8 pl-7 text-[12.5px] text-fg placeholder:text-fg-4 transition-[width,border-color] duration-200 focus:w-[280px] focus:border-accent/60 focus:outline-none lg:w-[240px]"
          />
          <Kbd className="pointer-events-none absolute right-1.5">/</Kbd>
        </label>
      </div>
    </header>
  )
}
