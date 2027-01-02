/**
 * Client for talking with the Chief of Staff by voice (`/api/voice`, backend voice.py).
 *
 * - `voiceStatus` / `prepareVoice`: whether voice can run, and the listening model's state (`prepareVoice` starts
 *   loading it; the first time it downloads once).
 * - `transcribe`: the recording as the raw request body; answers the words (`text` is empty when nothing real was
 *   heard: silence, or one of Whisper's silence phantoms).
 * - `speak`: text in, MP3 out (the free Microsoft Edge voice).
 * - Every refusal is a `VoiceError` whose message is one plain sentence. In the demo (`VITE_USE_FIXTURES=1`) voice is
 *   off: `voiceOffReason()` says so and nothing is fetched.
 */
import { apiBase, fetchRead, usingFixtures } from './client'

export type ListenState = 'idle' | 'loading' | 'ready' | 'error'

export interface VoiceStatus {
  /** Both free parts are installed; otherwise `reason` says why in one sentence. */
  ready: boolean
  reason: string | null
  listen: {
    installed: boolean
    engine: string
    /** The Whisper model from the Hermes voice settings (`stt.local.model`). */
    model: string
    language: string | null
    state: ListenState
    /** The model is on disk; when false, the first use downloads about `download_mb` MB. */
    downloaded: boolean
    download_mb: number | null
    error: string | null
  }
  speak: { installed: boolean; engine: string; voice: string; needs_internet: boolean }
  /** e.g. Hermes itself is set to a paid voice, but the Console uses the free one. */
  notes: string[]
  limits: { max_upload_bytes: number; max_seconds: number; max_speak_chars: number }
}

export interface Transcript {
  /** His words; empty when nothing real was heard. */
  text: string
  language: string | null
  duration_s: number | null
  /** A silence phantom ("Thank you.") was dropped. */
  dropped: boolean
}

export class VoiceError extends Error {
  /** The HTTP status; 0 when the Console could not be reached (or voice is off in the demo). */
  readonly status: number
  readonly reason: string | null
  constructor(status: number, message: string, reason: string | null = null) {
    super(message)
    this.name = 'VoiceError'
    this.status = status
    this.reason = reason
  }
}

const DEMO = 'Voice is off in the demo.'
const NO_VOICE_YET = 'This Console doesn’t have voice yet. Restart it to update.'
const UNREACHABLE = 'The Console didn’t answer.'

/** Why voice is off before anything is asked (the demo), else null. */
export function voiceOffReason(): string | null {
  return usingFixtures() ? DEMO : null
}

type Raw = Record<string, unknown>
const obj = (v: unknown): Raw => (v && typeof v === 'object' && !Array.isArray(v) ? (v as Raw) : {})
const bool = (v: unknown, fallback = false) => (typeof v === 'boolean' ? v : fallback)
const str = (v: unknown, fallback = '') => (typeof v === 'string' ? v : fallback)
const strOrNull = (v: unknown) => (typeof v === 'string' && v ? v : null)
const numOr = <T extends number | null>(v: unknown, fallback: T): number | T => (typeof v === 'number' && Number.isFinite(v) ? v : fallback)
const STATES: readonly ListenState[] = ['idle', 'loading', 'ready', 'error']

export function normalizeVoiceStatus(raw: unknown): VoiceStatus {
  const r = obj(raw)
  const listen = obj(r.listen)
  const speakPart = obj(r.speak)
  const limits = obj(r.limits)
  const state = str(listen.state, 'idle') as ListenState
  return {
    ready: bool(r.ready),
    reason: strOrNull(r.reason),
    listen: {
      installed: bool(listen.installed),
      engine: str(listen.engine, 'faster-whisper'),
      model: str(listen.model),
      language: strOrNull(listen.language),
      state: STATES.includes(state) ? state : 'idle',
      downloaded: bool(listen.downloaded),
      download_mb: numOr(listen.download_mb, null),
      error: strOrNull(listen.error),
    },
    speak: { installed: bool(speakPart.installed), engine: str(speakPart.engine, 'edge-tts'), voice: str(speakPart.voice), needs_internet: bool(speakPart.needs_internet, true) },
    notes: Array.isArray(r.notes) ? r.notes.filter((n): n is string => typeof n === 'string') : [],
    limits: {
      max_upload_bytes: numOr(limits.max_upload_bytes, 10 * 1024 * 1024),
      max_seconds: numOr(limits.max_seconds, 120),
      max_speak_chars: numOr(limits.max_speak_chars, 2000),
    },
  }
}

async function refusal(res: Response): Promise<VoiceError> {
  let body: Raw = {}
  try {
    body = obj(await res.json())
  } catch {
    // not JSON: the status says enough
  }
  if (res.status === 404 && typeof body.reason !== 'string') return new VoiceError(404, NO_VOICE_YET, 'missing')
  return new VoiceError(res.status, str(body.error) || `Voice failed (${res.status}).`, strOrNull(body.reason))
}

async function call(path: string, init: RequestInit = {}): Promise<Response> {
  if (usingFixtures()) throw new VoiceError(0, DEMO, 'demo')
  let res: Response
  try {
    // only a read (no method) has a time limit
    res = await (init.method ? fetch : fetchRead)(`${apiBase()}${path}`, init)
  } catch (e) {
    if (init.signal?.aborted) throw e
    throw new VoiceError(0, UNREACHABLE, 'unreachable')
  }
  if (!res.ok) throw await refusal(res)
  return res
}

export async function voiceStatus(signal?: AbortSignal): Promise<VoiceStatus> {
  return normalizeVoiceStatus(await (await call('/api/voice/status', { headers: { accept: 'application/json' }, signal })).json())
}

/** Starts loading the listening model (it downloads the first time) and answers the status at once. */
export async function prepareVoice(signal?: AbortSignal): Promise<VoiceStatus> {
  return normalizeVoiceStatus(await (await call('/api/voice/prepare', { method: 'POST', headers: { accept: 'application/json' }, signal })).json())
}

export async function transcribe(audio: Blob, signal?: AbortSignal): Promise<Transcript> {
  const res = await call('/api/voice/transcribe', {
    method: 'POST',
    headers: { accept: 'application/json', 'content-type': audio.type || 'application/octet-stream' },
    body: audio,
    signal,
  })
  const r = obj(await res.json())
  return { text: str(r.text).trim(), language: strOrNull(r.language), duration_s: numOr(r.duration_s, null), dropped: bool(r.dropped) }
}

/** The text in her voice, as MP3. */
export async function speak(text: string, signal?: AbortSignal): Promise<Blob> {
  const res = await call('/api/voice/speak', {
    method: 'POST',
    headers: { accept: 'audio/mpeg', 'content-type': 'application/json' },
    body: JSON.stringify({ text }),
    signal,
  })
  return res.blob()
}
