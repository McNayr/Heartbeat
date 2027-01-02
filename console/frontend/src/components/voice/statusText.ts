/** The voice status line's plain words (design part 3, item 6), and how her name reads in them. */
import { MASTER_CONTROL } from '../../lib/names'
import type { VoicePhase, VoiceView } from '../../lib/voice/session'

const ACTIVE: readonly VoicePhase[] = ['starting', 'listening', 'hearing', 'paused', 'transcribing', 'thinking', 'speaking', 'approval']

export const isVoiceActive = (view: VoiceView) => ACTIVE.includes(view.phase)

/** Her first name, or Master Control while the company has no Chief of Staff. */
export const herName = (name: string | null) => name ?? MASTER_CONTROL

const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1)

/** The status line's words; null when voice is off. */
export function voiceStatusText(view: VoiceView, name: string | null): string | null {
  switch (view.phase) {
    case 'off':
      return null
    case 'starting':
      return view.message ?? 'Getting voice ready…'
    case 'listening':
    case 'hearing':
      return view.message ? `${view.message} Listening…` : 'Listening…'
    case 'paused':
      return 'Paused while you type.'
    case 'transcribing':
      return 'Writing down what you said…'
    case 'thinking':
      return 'Thinking…'
    case 'speaking':
      return `${capital(herName(name))} is talking — talk or click to stop her`
    case 'approval':
      return 'Waiting for your OK on screen.'
    case 'error':
      return view.message ?? 'Voice stopped.'
  }
}
