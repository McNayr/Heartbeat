/**
 * The Chat page's voice conversation with the Chief of Staff (design part 3). One VoiceSession with the real
 * microphone, speaker and /api/voice, told what the chat does: busy, typing, an OK waiting on screen, and each new
 * reply, which it says in short (spokenText). Her first name comes from the company (the orchestrator profile's staff
 * row in GET /api/office), never from code.
 */
import { useQuery } from '@tanstack/react-query'
import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../../api/client'
import { prepareVoice, speak, transcribe, voiceOffReason, voiceStatus } from '../../api/voice'
import { openMic } from '../../lib/voice/mic'
import { playAudio } from '../../lib/voice/play'
import { VoiceSession, type VoiceDeps, type VoiceView } from '../../lib/voice/session'
import { spokenText } from '../../lib/voice/spokenText'
import { setVoiceHold } from '../chat/queueStore'

/** A reply in the open chat; `at` is epoch ms when known. */
export interface Reply {
  key: string
  text: string
  at: number | null
}

export interface VoiceChatInput {
  /** The chat is working on a turn. */
  busy: boolean
  /** The message box has text in it. */
  typing: boolean
  /** A run waits for his OK on screen. */
  approval: boolean
  /** The newest reply in the open chat. */
  latestReply: Reply | null
  /** Sends his words as his message; resolves whether it went. */
  send: (text: string) => Promise<boolean>
  /** Why voice cannot start now (the chat is not set up), else null. */
  blocked?: string | null
}

export interface VoiceChat {
  view: VoiceView
  /** In a conversation (not off, not stopped). */
  active: boolean
  /** Her first name; null when the company has no Chief of Staff (yet). */
  name: string | null
  /** The microphone button: start; while she talks, stop her; otherwise end the conversation. */
  press: () => void
  /** A click anywhere while she talks. */
  stopSpeaking: () => void
  /** He sent a typed message (not a queued one going out): "Please say it again" is not repeated. */
  typedSent: () => void
}

const OFF: VoiceView = { phase: 'off', message: null }

/** Whether `latest` came after `before` (the newest reply when the turn began). */
export function isNewerReply(latest: Reply | null, before: Reply | null): boolean {
  if (!latest) return false
  if (!before) return true
  if (latest.at != null && before.at != null) return latest.at > before.at
  return latest.key !== before.key
}

/**
 * Her first name: the orchestrator profile's staff row in GET /api/office. Its own query key, so the live updates
 * that refresh the Office (qk.office) do not read the whole company again for a name.
 */
function useChiefName(): string | null {
  const name = useQuery({
    queryKey: ['voice', 'chief-name'],
    queryFn: async () => (await api.office()).staff.find((s) => s.agent_kind === 'profile')?.name.trim().split(/\s+/)[0] || null,
    staleTime: 10 * 60_000,
    refetchOnWindowFocus: false,
    retry: 1,
  })
  return name.data ?? null
}

/** The real parts: the microphone, the speaker and the Console's /api/voice. */
const DEPS: VoiceDeps = {
  status: () => voiceStatus(),
  prepare: () => prepareVoice(),
  openMic,
  transcribe: (audio) => transcribe(audio),
  speak: (text, signal) => speak(text, signal),
  play: playAudio,
}

export function useVoiceChat(input: VoiceChatInput): VoiceChat {
  const name = useChiefName()
  const [view, setView] = useState<VoiceView>(OFF)
  /** Why voice is off before anything is asked (the demo, the chat not set up), shown after a click. */
  const [offReason, setOffReason] = useState<string | null>(null)
  const inputRef = useRef(input)
  /** Made by the first click (so the microphone is asked from it). */
  const sessionRef = useRef<VoiceSession | null>(null)
  /** The newest reply when the current turn began; undefined: no turn under way. */
  const turnStart = useRef<Reply | null | undefined>(undefined)

  useEffect(() => {
    inputRef.current = input
  })
  useEffect(() => sessionRef.current?.setBusy(input.busy), [input.busy])
  useEffect(() => sessionRef.current?.setTyping(input.typing), [input.typing])
  useEffect(() => {
    if (input.approval) sessionRef.current?.needApproval()
    else sessionRef.current?.approvalDone()
  }, [input.approval])
  useEffect(() => {
    const reply = inputRef.current.latestReply
    if (input.busy) {
      if (turnStart.current === undefined) turnStart.current = reply
      return
    }
    if (turnStart.current === undefined) return
    const before = turnStart.current
    turnStart.current = undefined
    sessionRef.current?.reply(reply && isNewerReply(reply, before) ? spokenText(reply.text) || null : null)
  }, [input.busy])
  useEffect(() => () => sessionRef.current?.end(), [])

  const press = useCallback(() => {
    const now = inputRef.current
    let session = sessionRef.current
    if (session?.active) {
      if (session.view.phase === 'speaking') session.stopSpeaking()
      else session.end()
      return
    }
    const off = voiceOffReason() ?? now.blocked ?? null
    setOffReason(off)
    if (off) return
    if (!session) {
      session = new VoiceSession(DEPS, { heard: (text) => inputRef.current.send(text), change: setView, hold: setVoiceHold })
      sessionRef.current = session
    }
    session.setBusy(now.busy)
    session.setTyping(now.typing)
    const started = session
    void started.start().then(() => {
      if (inputRef.current.approval) started.needApproval()
    })
  }, [])
  const stopSpeaking = useCallback(() => sessionRef.current?.stopSpeaking(), [])
  const typedSent = useCallback(() => sessionRef.current?.typedSent(), [])

  const active = view.phase !== 'off' && view.phase !== 'error'
  const shown: VoiceView = offReason && !active ? { phase: 'error', message: offReason } : view
  return { view: shown, active: shown.phase !== 'off' && shown.phase !== 'error', name, press, stopSpeaking, typedSent }
}
