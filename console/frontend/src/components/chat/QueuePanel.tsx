/** The messages waiting under the composer: edit, reorder, remove or send one now. */
import { useEffect, useState } from 'react'
import { ArrowDown, ArrowUp, Pencil, Play, X, Zap } from 'lucide-react'
import { edit, move, queueKey, remove, resume, sendNow, type QueuedMessage } from '../../chat/queue'
import { setEditing, updateQueue, useEditingId, useQueue, useQueueCount, useVoiceHold } from './queueStore'

const ICON_BUTTON =
  'flex size-6 shrink-0 items-center justify-center rounded-md text-fg-3 transition-colors duration-150 enabled:hover:bg-tint/10 enabled:hover:text-fg disabled:opacity-30'
const TEXT_BUTTON =
  'flex h-6 shrink-0 items-center gap-1 rounded-md border border-line-strong bg-tint/5 px-2 text-[11.5px] text-fg-2 transition-colors duration-150 enabled:hover:text-fg disabled:opacity-40'

function EditBox({ item, onSave, onCancel }: { item: QueuedMessage; onSave: (text: string) => void; onCancel: () => void }) {
  const [text, setText] = useState(item.text)
  return (
    <div className="flex min-w-0 flex-1 items-end gap-2">
      <textarea
        autoFocus
        rows={2}
        value={text}
        aria-label="Edit queued message"
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault()
            onSave(text)
          } else if (e.key === 'Escape') onCancel()
        }}
        className="min-w-0 flex-1 resize-none rounded-md border border-accent/60 bg-transparent px-2 py-1 text-[12.5px] text-fg focus:outline-none"
      />
      <button type="button" className={TEXT_BUTTON} onClick={() => onSave(text)}>
        Save
      </button>
      <button type="button" className={TEXT_BUTTON} onClick={onCancel}>
        Cancel
      </button>
    </div>
  )
}

/**
 * `working`: a turn runs, so "send now" interrupts it through `onStop`. Without `onStop` (the turn cannot be stopped
 * yet, or at all on the fallback stream) "send now" is off.
 */
export function QueuePanel({ sessionId, working, onStop }: { sessionId: string | null; working: boolean; onStop?: () => void }) {
  const key = queueKey(sessionId)
  const queue = useQueue(key)
  const elsewhere = useQueueCount() - queue.items.length
  const editing = useEditingId()
  const voiceHeld = useVoiceHold()
  // Leaving the page or the chat ends an edit, so its message is not held back for good.
  useEffect(() => () => setEditing(null), [key])

  if (queue.items.length === 0 && elsewhere <= 0) return null

  // While voice holds the queue, "send now" only puts the message first: it goes out when voice lets go.
  const sendLabel = `${voiceHeld ? 'Send next' : 'Send now'}${working ? ' (interrupt)' : ''}`
  const sendTitle = voiceHeld
    ? working
      ? 'Stops the running turn (its reply is lost) and puts this one first; it goes out when voice lets the queue go'
      : 'Puts this one first; it goes out when voice lets the queue go'
    : working
      ? 'Stops the running turn (its reply is lost) and sends this'
      : 'Send this one now'

  const sendItNow = (id: string) => {
    updateQueue(key, (q) => sendNow(q, id))
    if (working) onStop?.()
  }

  return (
    <div className="mx-auto mt-2 max-w-[860px]" data-testid="chat-queue">
      {queue.items.length > 0 && (
        <>
          <div className="mb-1 flex items-center gap-2 text-[11.5px] text-fg-3">
            <span className="font-medium text-fg-2">Queued · {queue.items.length}</span>
            {queue.held ? (
              <>
                <span role="status" className="text-unranked">
                  {queue.items.some((m) => m.unsure)
                    ? 'Paused: a message may already have been sent. Check the chat before you resume.'
                    : 'Paused: the last turn did not finish normally.'}
                </span>
                <button type="button" className={TEXT_BUTTON} onClick={() => updateQueue(key, resume)}>
                  <Play className="size-3" aria-hidden />
                  Resume
                </button>
              </>
            ) : (
              <span>
                {voiceHeld && queue.items.some((m) => !m.sending)
                  ? 'Voice is holding the queue for now.'
                  : 'Sent one at a time, as each turn finishes.'}
              </span>
            )}
          </div>
          <ol aria-label="Queued messages" className="flex max-h-44 flex-col gap-1 overflow-y-auto">
            {queue.items.map((item, i) => (
              <li key={item.id} data-testid="chat-queue-item" className="flex items-start gap-1.5 rounded-card border border-line px-2.5 py-1.5">
                {editing === item.id ? (
                  <EditBox
                    item={item}
                    onCancel={() => setEditing(null)}
                    onSave={(text) => {
                      updateQueue(key, (q) => edit(q, item.id, text))
                      setEditing(null)
                    }}
                  />
                ) : item.sending ? (
                  <>
                    <p className="min-w-0 flex-1 whitespace-pre-wrap break-words text-[12.5px] leading-6 text-fg-3">{item.text}</p>
                    <span className="shrink-0 text-[11.5px] leading-6 text-fg-3">Sending…</span>
                  </>
                ) : (
                  <>
                    <p className="min-w-0 flex-1 whitespace-pre-wrap break-words text-[12.5px] leading-6 text-fg-2">{item.text}</p>
                    <button type="button" className={ICON_BUTTON} aria-label="Move up" title="Move up" disabled={i === 0} onClick={() => updateQueue(key, (q) => move(q, item.id, -1))}>
                      <ArrowUp className="size-3.5" aria-hidden />
                    </button>
                    <button type="button" className={ICON_BUTTON} aria-label="Move down" title="Move down" disabled={i === queue.items.length - 1} onClick={() => updateQueue(key, (q) => move(q, item.id, 1))}>
                      <ArrowDown className="size-3.5" aria-hidden />
                    </button>
                    <button type="button" className={ICON_BUTTON} aria-label="Edit" title="Edit" onClick={() => setEditing(item.id)}>
                      <Pencil className="size-3.5" aria-hidden />
                    </button>
                    <button type="button" className={ICON_BUTTON} aria-label="Remove" title="Remove" onClick={() => updateQueue(key, (q) => remove(q, item.id))}>
                      <X className="size-3.5" aria-hidden />
                    </button>
                    <button
                      type="button"
                      className={TEXT_BUTTON}
                      disabled={working && !onStop}
                      title={sendTitle}
                      onClick={() => sendItNow(item.id)}
                    >
                      <Zap className="size-3" aria-hidden />
                      {sendLabel}
                    </button>
                  </>
                )}
              </li>
            ))}
          </ol>
        </>
      )}
      {elsewhere > 0 && <p className="mt-1 text-[11px] text-fg-4">{elsewhere} queued in other chats. They send when you open that chat.</p>}
    </div>
  )
}
