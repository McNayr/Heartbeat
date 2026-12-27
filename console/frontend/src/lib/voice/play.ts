/** Plays her reply (MP3 from /api/voice/speak) in an `Audio` element; stops at once when the signal aborts. */

const BLOCKED = 'The browser didn’t let the reply play out loud.'
const BROKEN = 'The reply’s sound couldn’t be played.'

export function playAudio(audio: Blob, signal: AbortSignal): Promise<void> {
  if (signal.aborted) return Promise.resolve()
  return new Promise<void>((resolve, reject) => {
    const url = URL.createObjectURL(audio)
    const element = new Audio(url)
    let settled = false
    const finish = (error?: Error) => {
      if (settled) return
      settled = true
      signal.removeEventListener('abort', onAbort)
      element.onended = null
      element.onerror = null
      element.pause()
      URL.revokeObjectURL(url)
      if (error) reject(error)
      else resolve()
    }
    const onAbort = () => finish()
    signal.addEventListener('abort', onAbort, { once: true })
    element.onended = () => finish()
    element.onerror = () => finish(new Error(BROKEN))
    element.play().catch((e: unknown) => finish(new Error(e instanceof DOMException && e.name === 'NotAllowedError' ? BLOCKED : BROKEN)))
  })
}
