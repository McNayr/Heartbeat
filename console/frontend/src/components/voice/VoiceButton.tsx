/** The microphone button by the chat box, and the one plain status line under it (design part 3, items 1 and 6). */
import { Mic, MicOff, Volume2 } from 'lucide-react'
import { cn } from '../../lib/cn'
import type { VoiceView } from '../../lib/voice/session'
import { herName, isVoiceActive, voiceStatusText } from './statusText'

export function VoiceButton({ view, name, onPress }: { view: VoiceView; name: string | null; onPress: () => void }) {
  const active = isVoiceActive(view)
  const label = !active ? `Talk with ${herName(name)}` : view.phase === 'speaking' ? `Stop ${herName(name)} talking` : 'End the voice conversation'
  const Icon = view.phase === 'speaking' ? Volume2 : view.phase === 'error' ? MicOff : Mic
  return (
    <button
      type="button"
      data-voice-button
      data-testid="voice-button"
      data-phase={view.phase}
      aria-label={label}
      aria-pressed={active}
      title={view.phase === 'error' && view.message ? view.message : label}
      onClick={onPress}
      className={cn(
        'relative flex size-8 shrink-0 items-center justify-center rounded-md border transition-colors duration-150',
        active ? 'border-accent bg-accent-soft text-accent-strong' : 'border-line-strong text-fg-3 hover:border-accent/50 hover:text-fg',
        view.phase === 'error' && 'border-attention/50 text-attention',
      )}
    >
      <Icon className="size-4" aria-hidden />
      {view.phase === 'hearing' && <span className="absolute -right-0.5 -top-0.5 size-2 animate-pulse rounded-full bg-accent" aria-hidden />}
    </button>
  )
}

export function VoiceStatusLine({ view, name }: { view: VoiceView; name: string | null }) {
  const text = voiceStatusText(view, name)
  if (!text) return null
  return (
    <span role="status" data-testid="voice-status" data-phase={view.phase} className={cn('ml-3 truncate text-[11.5px]', view.phase === 'error' ? 'text-attention' : 'text-fg-2')}>
      {text}
    </span>
  )
}
