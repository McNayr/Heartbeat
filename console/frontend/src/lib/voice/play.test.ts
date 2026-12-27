import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { playAudio } from './play'

/** A fake `Audio` element, kept in this file. */
class FakeAudio {
  static made: FakeAudio[] = []
  static refuse: DOMException | null = null
  paused = true
  onended: (() => void) | null = null
  onerror: (() => void) | null = null
  readonly src: string
  constructor(src: string) {
    this.src = src
    FakeAudio.made.push(this)
  }
  play() {
    if (FakeAudio.refuse) return Promise.reject(FakeAudio.refuse)
    this.paused = false
    return Promise.resolve()
  }
  pause() {
    this.paused = true
  }
  removeAttribute(_name: string) {}
  load() {}
}

let revoked: string[] = []
beforeEach(() => {
  FakeAudio.made = []
  FakeAudio.refuse = null
  revoked = []
  vi.stubGlobal('Audio', FakeAudio)
  vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:reply-1')
  vi.spyOn(URL, 'revokeObjectURL').mockImplementation((url: string) => void revoked.push(url))
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

const mp3 = new Blob(['mp3'], { type: 'audio/mpeg' })

describe('playAudio', () => {
  it('plays the reply and finishes when it ends', async () => {
    let done = false
    const played = playAudio(mp3, new AbortController().signal).then(() => (done = true))
    await Promise.resolve()
    const audio = FakeAudio.made[0]!
    expect(audio.src).toBe('blob:reply-1')
    expect(audio.paused).toBe(false)
    expect(done).toBe(false)
    audio.onended?.()
    await played
    expect(revoked).toEqual(['blob:reply-1'])
  })

  it('stops at once when told to', async () => {
    const stop = new AbortController()
    const played = playAudio(mp3, stop.signal)
    await Promise.resolve()
    stop.abort()
    await played
    expect(FakeAudio.made[0]!.paused).toBe(true)
    expect(revoked).toEqual(['blob:reply-1'])
  })

  it('plays nothing when already told to stop', async () => {
    const stop = new AbortController()
    stop.abort()
    await playAudio(mp3, stop.signal)
    expect(FakeAudio.made).toHaveLength(0)
  })

  it('says why in plain words when the browser blocks the sound', async () => {
    FakeAudio.refuse = new DOMException('play() failed', 'NotAllowedError')
    await expect(playAudio(mp3, new AbortController().signal)).rejects.toThrow('The browser didn’t let the reply play out loud.')
    expect(revoked).toEqual(['blob:reply-1'])
  })

  it('says so when the audio cannot be played', async () => {
    const played = playAudio(mp3, new AbortController().signal)
    await Promise.resolve()
    FakeAudio.made[0]!.onerror?.()
    await expect(played).rejects.toThrow('The reply’s sound couldn’t be played.')
  })
})
