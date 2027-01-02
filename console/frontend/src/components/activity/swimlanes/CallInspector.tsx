import { X } from 'lucide-react'
import { ApiError } from '../../../api/client'
import { cn } from '../../../lib/cn'
import { clockOf, formatDuration, plainToolName } from '../../chat/toolNames'
import { ErrorState, LoadingState } from '../../ui/EmptyState'
import { KeyValue, Section } from '../../ui/SidePanel'
import { STATUS_TEXT, useToolCall, type Lane, type ToolCall } from './toolCalls'

function Text({ value, empty, failed }: { value: string | null | undefined; empty: string; failed?: boolean }) {
  if (!value) return <p className="text-[12px] text-fg-3">{empty}</p>
  return (
    <pre
      className={cn(
        'max-h-[40vh] overflow-auto rounded-md border bg-canvas/60 px-3 py-2 font-mono text-[11px] leading-relaxed break-words whitespace-pre-wrap text-fg-2',
        failed ? 'border-attention/40' : 'border-line',
      )}
    >
      {value}
    </pre>
  )
}

/**
 * The side inspector: one call's input, output, duration and failure. It stays open while the lanes move on; `lane` and
 * `call` are what the list knows (null once the call has left the window), shown while the rest loads.
 */
export function CallInspector({ laneId, callId, lane, call, onClose }: { laneId: string; callId: string; lane: Lane | null; call: ToolCall | null; onClose: () => void }) {
  const detail = useToolCall(laneId, callId)
  const foundLane = detail.data?.lanes[0] ?? lane
  const loaded = detail.data?.lanes[0]?.calls[0]
  const shown = loaded ?? call
  const said = detail.error instanceof ApiError ? (detail.error.body as { error?: unknown } | null)?.error : undefined
  // Only the server's own answer says the call is gone: any other 404 says nothing about it.
  const gone = detail.error instanceof ApiError && detail.error.status === 404 && said === 'tool call not found'
  // The server's sentence for a source it could not read, which names that source.
  const unread = typeof said === 'string' && said.startsWith('tool call unknown:') ? said : null

  return (
    <aside aria-label="Tool call" data-testid="call-inspector" className="flex w-[400px] max-w-[45%] shrink-0 flex-col border-l border-line bg-panel">
      <header className="flex items-start gap-3 border-b border-line px-4 py-3">
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-[14px] font-semibold text-fg">{shown ? plainToolName(shown.tool) : 'Tool call'}</h2>
          {foundLane && (
            <p className="truncate text-[12px] text-fg-3">
              {foundLane.agent} · {foundLane.title ?? 'n/a'}
            </p>
          )}
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close tool call"
          className="rounded-md border border-transparent p-1 text-fg-3 transition-colors duration-150 hover:border-line-strong hover:bg-tint/5 hover:text-fg"
        >
          <X className="size-4" aria-hidden />
        </button>
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {shown && (
          <Section title="Call">
            {shown.status === 'error' && (
              <p role="alert" className="mb-2 rounded-md border border-attention/40 bg-attention-soft px-3 py-1.5 text-[12px] text-fg">
                This call failed. Its output below says why, if the tool gave a reason.
              </p>
            )}
            <KeyValue
              rows={[
                ['Result', shown.status === 'pending' ? 'None recorded: still running, or it never finished' : STATUS_TEXT[shown.status]],
                ['Duration', formatDuration(shown.duration_s) || 'n/a'],
                ['Started', clockOf(shown.started_at) || 'n/a'],
                ['Ended', clockOf(shown.ended_at) || 'n/a'],
                ['Tool', shown.tool || 'n/a', { mono: true }],
                ['Folder', foundLane?.cwd ?? 'n/a', { mono: true }],
                ['Session', foundLane?.session_id ?? 'n/a', { mono: true }],
              ]}
            />
            <p className="mt-2 text-[11.5px] text-fg-3">The duration runs from the call to its result, so it includes any wait for approval.</p>
          </Section>
        )}
        {loaded ? (
          <>
            <Section title="Input">
              <Text value={loaded.input} empty="n/a: no input was recorded." />
            </Section>
            <Section title="Output">
              <Text
                value={loaded.output}
                empty={loaded.status === 'pending' ? 'n/a: no result is recorded yet.' : 'n/a: the tool returned no text.'}
                failed={loaded.status === 'error'}
              />
            </Section>
          </>
        ) : gone ? (
          <p className="px-4 py-3 text-[12.5px] text-fg-2">This call is no longer in the part of the transcript the Console reads, so its input and output cannot be shown.</p>
        ) : detail.error ? (
          <>
            {unread && <p className="px-4 pt-3 text-[12.5px] break-words text-fg-2 first-letter:uppercase">{unread}</p>}
            <ErrorState error={detail.error} what="this tool call" className="m-4" />
          </>
        ) : (
          <LoadingState label="Reading the call…" className="px-4 py-3" />
        )}
      </div>
    </aside>
  )
}
