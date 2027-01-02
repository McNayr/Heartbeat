/**
 * "Tell Master Control…": the words join the open chat's queue (the same one the Chat page fills), and QueueDrain,
 * which sits above the routes, sends them when that chat is free.
 */
import { useState } from 'react'
import { Link } from 'react-router'
import { Send } from 'lucide-react'
import { useHealth } from '../../api/queries'
import { add, queueKey } from '../../chat/queue'
import { useChatState } from '../chat/chatState'
import { newQueueId, updateQueue, useQueue } from '../chat/queueStore'
import { StartProject } from '../start/StartProject'

export function RambleBox() {
  const chat = useChatState()
  const health = useHealth()
  const queue = useQueue(queueKey(chat.openId))
  const [draft, setDraft] = useState('')
  const [lastId, setLastId] = useState<string | null>(null)

  // The same rule as the Chat composer: a 503 is forgotten once a later health poll says the orchestrator is ready.
  const ready = health.data?.sources.orchestrator
  const unconfigured = ready === false || (chat.refused != null && !(ready === true && health.dataUpdatedAt > chat.refused.at))

  const enqueue = (text: string) => {
    const id = newQueueId()
    updateQueue(queueKey(chat.openId), (q) => add(q, text, id, Date.now()))
    setLastId(id)
  }

  const submit = () => {
    const text = draft.trim()
    if (!text || unconfigured) return
    enqueue(text)
    setDraft('')
  }

  const waiting = lastId != null && queue.items.some((m) => m.id === lastId)
  const status = unconfigured
    ? 'Master Control is not set up yet, so nothing can be sent.'
    : lastId == null
      ? null
      : !waiting
        ? 'Sent to Master Control.'
        : queue.held
          ? 'Saved, but the chat’s queue is on hold. Open the chat to resume it.'
          : 'Queued. It goes when Master Control is free.'

  return (
    <div>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          submit()
        }}
      >
        <div className="glass flex items-center gap-2 rounded-card p-1.5 focus-within:border-accent/60">
          <textarea
            rows={1}
            value={draft}
            disabled={unconfigured}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault()
                submit()
              }
            }}
            aria-label="Tell Master Control"
            placeholder="Tell Master Control…"
            className="h-8 min-w-0 flex-1 resize-none bg-transparent px-2 py-1 text-[14px] text-fg placeholder:text-fg-4 focus:outline-none"
          />
          <Link to="/chat" className="shrink-0 text-[11.5px] text-fg-3 hover:text-fg">
            Open the chat
          </Link>
          <button
            type="submit"
            disabled={unconfigured || !draft.trim()}
            className="flex h-8 items-center gap-1.5 rounded-md bg-accent px-3 text-[12.5px] font-medium text-on-accent hover:bg-accent-strong disabled:bg-tint/10 disabled:text-fg-4"
          >
            <Send className="size-3.5" aria-hidden />
            Send
          </button>
        </div>
        <p role="status" className={status ? 'mt-1 px-1 text-[11.5px] text-fg-3' : 'sr-only'}>
          {status}
        </p>
      </form>
      <StartProject unconfigured={unconfigured} onSend={enqueue} />
    </div>
  )
}
