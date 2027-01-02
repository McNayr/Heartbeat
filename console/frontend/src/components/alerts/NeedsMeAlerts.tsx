/**
 * Tells him, away from the tab, that an approval or an escalation waits: a count in the tab title and, once he allows
 * it, one silent browser notification per item. Questions can wait, so they count for neither.
 */
import { focusManager, useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router'
import { api } from '../../api/client'
import { qk, TODAY_POLL_MS } from '../../api/queries'
import type { Today } from '../../api/today'
import { route } from '../today/plain'

const SEEN_KEY = 'heartbeat.alerts.seen'

/** The ids already announced, here or in another tab; null when storage is off or garbled. */
function storedSeen(): string[] | null {
  try {
    const raw: unknown = JSON.parse(localStorage.getItem(SEEN_KEY) ?? '[]')
    return Array.isArray(raw) ? raw.filter((id) => typeof id === 'string') : null
  } catch {
    return null
  }
}

function storeSeen(ids: string[]): void {
  try {
    localStorage.setItem(SEEN_KEY, JSON.stringify(ids))
  } catch {
    // storage off: this tab still remembers
  }
}

/** What waits for him, and whether everything it can come from was read. */
function waiting(data: Today) {
  return {
    items: (data.needs_you ?? data.needs_you_partial).filter((n) => n.kind !== 'question'),
    complete: data.needs_you !== null || (data.needs_you_unread.length > 0 && data.needs_you_unread.every((s) => s === 'questions')),
  }
}

/** Puts `count` before the title, behind the chat's working dot (state/chat.tsx). */
function setTitleCount(count: string) {
  document.title = document.title.replace(/^(● )?(?:\((?:\d+\+?|\?)\) ?)?/, (_all, dot: string | undefined) => `${dot ?? ''}${count && `(${count}) `}`)
}

const permissionNow = (): NotificationPermission => (typeof Notification === 'undefined' ? 'denied' : Notification.permission)

export function NeedsMeAlerts() {
  const navigate = useNavigate()
  const [permission, setPermission] = useState(permissionNow)
  const announced = useRef<string[] | null>(null)
  // useToday's read, which stops in a hidden tab: this one goes on. A retry there would wait for the tab to be shown
  // and hold up every later poll, so a hidden tab leaves it to the next poll.
  const today = useQuery({
    queryKey: qk.today,
    queryFn: api.today,
    refetchInterval: TODAY_POLL_MS,
    refetchIntervalInBackground: true,
    retry: (failures) => failures < 1 && focusManager.isFocused(),
  })
  const { data } = today

  const now = data && !today.isError && today.fetchStatus !== 'paused' ? waiting(data) : null
  const found = now?.items.length ?? 0
  const count = now?.complete ? (found ? `${found}` : '') : found ? `${found}+` : '?'

  useEffect(() => setTitleCount(count), [count])
  useEffect(() => () => setTitleCount(''), [])

  useEffect(() => {
    if (!data) return
    const { items, complete } = waiting(data)
    const stored = storedSeen()
    // With nothing to remember by, what waits now may have been announced before a reload: it counts as seen.
    const first = stored === null && announced.current === null
    const seen = new Set([...(stored ?? []), ...(announced.current ?? [])])
    const ids = items.map((n) => n.id)
    // Only a full reading shows that something was settled.
    announced.current = complete ? ids : [...new Set([...seen, ...ids])]
    storeSeen(announced.current)
    if (first || permissionNow() !== 'granted') return
    for (const item of items) {
      if (seen.has(item.id)) continue
      seen.add(item.id)
      try {
        // Fixed words: the item's own may quote a prompt, and notifications are kept by the desktop.
        const note = new Notification(item.kind === 'approval' ? 'An approval is waiting for you' : 'Something was escalated to you', { tag: item.id, silent: true })
        note.onclick = () => {
          window.focus()
          if (route(item.open)) void navigate(route(item.open))
          note.close()
        }
      } catch {
        return // a browser that only notifies from a service worker: the title still counts
      }
    }
  }, [data, navigate])

  if (permission !== 'default' || found === 0) return null
  return (
    <div className="flex shrink-0 items-center justify-end border-b border-line px-4 py-1">
      <button
        type="button"
        onClick={() => void Notification.requestPermission().then(setPermission)}
        className="rounded-md border border-line px-2.5 py-0.5 text-[12px] text-fg-2 hover:border-accent/50 hover:text-fg"
      >
        Turn on notifications
      </button>
    </div>
  )
}
