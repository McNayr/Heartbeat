/**
 * GET /api/tool-calls: every agent's recent tool calls, one lane per agent (backend tool_calls.py). The list carries no
 * inputs or outputs; asking for one call (`lane` + `call`) brings them, with secrets already hidden by the server.
 */
import { useQuery } from '@tanstack/react-query'
import { ApiError, apiBase, fetchRead, fixtureResponse, usingFixtures } from '../../../api/client'

/** `pending`: no result is recorded, so the call still runs or never finished. */
export type CallStatus = 'ok' | 'error' | 'pending'

export interface ToolCall {
  id: string
  tool: string
  label: string
  status: CallStatus
  /** Epoch seconds. */
  started_at: number
  ended_at: number | null
  duration_s: number | null
  input?: string | null
  output?: string | null
}

export interface Lane {
  id: string
  source: string
  agent: string
  title: string | null
  cwd: string | null
  session_id: string
  parent: string | null
  last_activity_at: number
  truncated: boolean
  calls: ToolCall[]
}

export interface ToolCallsDocument {
  /** The server's clock (epoch seconds): the right edge of the time axis. */
  now: number
  minutes: number
  lanes: Lane[]
  lanes_left_out: number
  sources: Array<{ source: string; available: boolean; error: string | null }>
}

export const WINDOWS = ['5', '15', '30', '60'] as const
export type WindowMinutes = (typeof WINDOWS)[number]

/** The event stream only announces agents and boards, so the lanes poll at the contract's floor while on screen. */
const REFRESH_MS = 5_000

async function getToolCalls(query: string): Promise<ToolCallsDocument> {
  const path = `/api/tool-calls?${query}`
  let status: number
  let body: unknown
  if (usingFixtures()) {
    ;({ status, body } = fixtureResponse('GET', path))
  } else {
    const res = await fetchRead(`${apiBase()}${path}`, { headers: { accept: 'application/json' } })
    status = res.status
    body = await res.json().catch(() => null)
  }
  if (status >= 400) throw new ApiError(status, path, body)
  const raw = body as Partial<ToolCallsDocument> | null
  // An answer without its lanes or their calls is not one that says there were none.
  if (!Array.isArray(raw?.lanes) || !raw.lanes.every((lane) => Array.isArray(lane?.calls))) {
    throw new Error("The Console's answer could not be read as tool calls.")
  }
  return {
    now: raw.now ?? Date.now() / 1000,
    minutes: raw.minutes ?? 15,
    lanes: raw.lanes,
    lanes_left_out: raw.lanes_left_out ?? 0,
    sources: raw.sources ?? [],
  }
}

export function useToolCalls(minutes: WindowMinutes) {
  return useQuery({ queryKey: ['tool-calls', minutes], queryFn: () => getToolCalls(`minutes=${minutes}`), refetchInterval: REFRESH_MS })
}

/** One call with its input and output; asked again only while it has no result. */
export function useToolCall(lane: string, call: string) {
  return useQuery({
    queryKey: ['tool-calls', 'call', lane, call],
    queryFn: () => getToolCalls(new URLSearchParams({ lane, call }).toString()),
    refetchInterval: (query) => (query.state.data?.lanes[0]?.calls[0]?.status === 'pending' ? REFRESH_MS : false),
  })
}

export const STATUS_TEXT: Record<CallStatus, string> = { ok: 'Worked', error: 'Failed', pending: 'No result yet' }

const SOURCE_NAMES: Record<string, string> = { hermes: 'Hermes', claude_code: 'Claude Code', codex: 'Codex', antigravity: 'Antigravity' }
export const sourceName = (source: string): string => SOURCE_NAMES[source] ?? source

// ------------------------------------------------------------------ geometry

export interface PlacedCall {
  call: ToolCall
  /** Percent of the time axis. */
  left: number
  width: number
  track: number
}

export const MAX_TRACKS = 3
/** A mark never looks shorter than this share of the axis, so calls closer than that go on separate tracks. */
const MIN_SHARE = 1 / 80

/** Where each call sits between `now - minutes` and `now`. Calls that overlap are stacked, on at most MAX_TRACKS tracks. */
export function placeCalls(calls: ToolCall[], now: number, minutes: number): PlacedCall[] {
  const span = minutes * 60
  const from = now - span
  const busyUntil: number[] = []
  const share = (t: number) => Math.min(1, Math.max(0, (t - from) / span))
  return calls.map((call) => {
    const start = share(call.started_at)
    const end = Math.max(start, share(call.ended_at ?? now))
    let track = busyUntil.findIndex((until) => until <= start)
    if (track < 0) track = Math.min(busyUntil.length, MAX_TRACKS - 1)
    busyUntil[track] = Math.max(busyUntil[track] ?? 0, end, start + MIN_SHARE)
    return { call, left: start * 100, width: (end - start) * 100, track }
  })
}
