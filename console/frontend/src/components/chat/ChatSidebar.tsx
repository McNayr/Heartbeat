import { MessageSquarePlus } from 'lucide-react'
import { cn } from '../../lib/cn'
import { MASTER_CONTROL } from '../../lib/names'
import { relativeTime } from '../../lib/time'
import { Freshness } from '../page/Freshness'
import { RawDetail } from '../ui/NoAnswer'
import type { RunSignal } from './chatState'

export interface SidebarChat {
  id: string
  title: string
  /** Epoch seconds. */
  startedAt: number | null
  signal: RunSignal | null
}

/** `ready` with `failed` or `paused`: the chats shown are from an earlier read. */
export type SidebarState = { kind: 'loading' } | { kind: 'ready'; failed?: boolean; paused?: boolean } | { kind: 'unavailable' } | { kind: 'error'; message: string; raw?: string }

const when = (startedAt: number | null) => (startedAt != null ? relativeTime(new Date(startedAt * 1000).toISOString()) : 'just now')

/** New chat, then the chats: working ones first, then the newest. The open one is highlighted. */
export function ChatSidebar({ chats, openId, state, onOpen, onNew }: { chats: SidebarChat[]; openId: string | null; state: SidebarState; onOpen: (id: string) => void; onNew: () => void }) {
  const notCurrent = state.kind === 'ready' && !!(state.failed || state.paused)
  return (
    <aside aria-label="Chats" data-testid="chat-sidebar" className="flex w-[240px] shrink-0 flex-col border-r border-line bg-panel/40">
      <div className="p-2">
        <button
          type="button"
          onClick={onNew}
          className="flex w-full items-center gap-2 rounded-md border border-line-strong bg-tint/[0.03] px-2.5 py-1.5 text-[12.5px] font-medium text-fg-2 transition-colors duration-150 hover:border-accent/50 hover:text-fg"
        >
          <MessageSquarePlus className="size-3.5" aria-hidden />
          New chat
        </button>
      </div>
      <ul aria-label="Past chats" className="min-h-0 flex-1 space-y-0.5 overflow-y-auto px-2 pb-2">
        {chats.map((c) => {
          const open = c.id === openId
          return (
            <li key={c.id}>
              <button
                type="button"
                data-testid="chat-row"
                data-session={c.id}
                aria-current={open ? 'true' : undefined}
                onClick={() => onOpen(c.id)}
                title={c.title}
                className={cn(
                  'flex w-full flex-col gap-0.5 rounded-md border px-2.5 py-1.5 text-left transition-colors duration-150',
                  open ? 'border-accent/40 bg-accent-soft' : 'border-transparent hover:bg-tint/[0.04]',
                )}
              >
                <span className="flex w-full min-w-0 items-center gap-1.5">
                  <span data-testid="chat-row-title" className={cn('min-w-0 flex-1 truncate text-[12.5px]', open ? 'text-fg' : 'text-fg-2')}>
                    {c.title}
                  </span>
                  {c.signal && (
                    <span
                      data-testid="chat-row-working"
                      data-tone={c.signal}
                      title={c.signal === 'approval' ? 'Waiting for your approval' : 'Working'}
                      className={cn('size-2 shrink-0 rounded-full', c.signal === 'approval' ? 'bg-unranked' : 'bg-accent anim-pulse')}
                    >
                      <span className="sr-only">{c.signal === 'approval' ? 'waiting for your approval' : 'working'}</span>
                    </span>
                  )}
                </span>
                <span className="text-[10.5px] text-fg-4">{when(c.startedAt)}</span>
              </button>
            </li>
          )
        })}
      </ul>
      {state.kind !== 'ready' && (
        <p role="status" data-testid="chat-sidebar-state" className="px-4 pb-3 text-[11.5px] leading-relaxed text-fg-4">
          {state.kind === 'loading' && 'Reading your chats…'}
          {state.kind === 'unavailable' && `Past chats need ${MASTER_CONTROL}’s run support, which this Console server does not have. This chat still works.`}
          {state.kind === 'error' && `Could not read your chats: ${state.message}`}
        </p>
      )}
      {state.kind === 'error' && state.raw && <RawDetail text={state.raw} className="px-4 pb-3" />}
      {state.kind === 'ready' && notCurrent && (
        <div className="px-4 pb-3">
          <Freshness at={null} failed={state.failed} paused={state.paused} what="your chats" nameWhenOld quiet />
        </div>
      )}
      {state.kind === 'ready' && chats.length === 0 && (
        <p role="status" data-testid="chat-sidebar-state" className="px-4 pb-3 text-[11.5px] leading-relaxed text-fg-4">
          {notCurrent ? 'Chats unknown.' : 'No chats yet. Send a message and it shows up here.'}
        </p>
      )}
    </aside>
  )
}
