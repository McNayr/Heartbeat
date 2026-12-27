import { afterEach, describe, expect, it, vi } from 'vitest'
import { prepareVoice, speak, transcribe, voiceOffReason, VoiceError, voiceStatus } from './voice'

const STATUS = {
  ready: true,
  reason: null,
  listen: { installed: true, engine: 'faster-whisper', model: 'base', language: null, state: 'idle', downloaded: false, download_mb: 145, error: null },
  speak: { installed: true, engine: 'edge-tts', voice: 'en-US-AriaNeural', needs_internet: true },
  notes: [],
  limits: { max_upload_bytes: 10485760, max_seconds: 120, max_speak_chars: 2000 },
}

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

function stubFetch(answer: (url: string, init?: RequestInit) => Response | Promise<Response>) {
  const calls: Array<{ url: string; init?: RequestInit }> = []
  vi.stubGlobal(
    'fetch',
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url
      calls.push({ url, init })
      return Promise.resolve(answer(url, init))
    }),
  )
  return calls
}

afterEach(() => {
  vi.unstubAllEnvs()
})

describe('voice API (/api/voice)', () => {
  it('reads the status and fills what an older backend leaves out', async () => {
    stubFetch(() => json({ ready: false, reason: 'The voice add-on isn’t installed yet.' }))
    const status = await voiceStatus()
    expect(status.ready).toBe(false)
    expect(status.reason).toBe('The voice add-on isn’t installed yet.')
    expect(status.listen.state).toBe('idle')
    expect(status.notes).toEqual([])
    expect(status.speak.voice).toBe('')
  })

  it('posts prepare and returns the status it answers', async () => {
    const calls = stubFetch(() => json({ ...STATUS, listen: { ...STATUS.listen, state: 'loading' } }))
    const status = await prepareVoice()
    expect(status.listen.state).toBe('loading')
    expect(calls[0]).toMatchObject({ url: '/api/voice/prepare', init: { method: 'POST' } })
  })

  it('sends the recording as the raw body and returns the words', async () => {
    const calls = stubFetch(() => json({ text: 'Plan the week.', language: 'en', duration_s: 2.4, dropped: false }))
    const audio = new Blob(['webm-bytes'], { type: 'audio/webm;codecs=opus' })
    expect(await transcribe(audio)).toEqual({ text: 'Plan the week.', language: 'en', duration_s: 2.4, dropped: false })
    expect(calls[0]!.url).toBe('/api/voice/transcribe')
    expect(calls[0]!.init?.method).toBe('POST')
    expect(calls[0]!.init?.body).toBe(audio)
    expect(new Headers(calls[0]!.init?.headers).get('content-type')).toBe('audio/webm;codecs=opus')
  })

  it('posts the text to speak and returns the audio', async () => {
    const calls = stubFetch(() => new Response(new Uint8Array([0x49, 0x44, 0x33]), { status: 200, headers: { 'content-type': 'audio/mpeg' } }))
    const audio = await speak('Your week is clear.')
    expect(audio.size).toBe(3)
    expect(calls[0]!.url).toBe('/api/voice/speak')
    expect(JSON.parse(String(calls[0]!.init?.body))).toEqual({ text: 'Your week is clear.' })
  })

  it('turns a refusal into a VoiceError with the plain sentence and the reason', async () => {
    stubFetch(() => json({ error: 'The free voice service couldn’t be reached. Check the internet connection.', reason: 'offline' }, 502))
    const failure = await speak('Hello.').catch((e: unknown) => e)
    expect(failure).toBeInstanceOf(VoiceError)
    expect(failure).toMatchObject({ status: 502, reason: 'offline', message: 'The free voice service couldn’t be reached. Check the internet connection.' })
  })

  it('says plainly when the Console has no voice yet (404) or cannot be reached', async () => {
    stubFetch(() => json({ error: 'not found' }, 404))
    await expect(voiceStatus()).rejects.toMatchObject({ status: 404, message: 'This Console doesn’t have voice yet. Restart it to update.' })
    vi.stubGlobal('fetch', vi.fn(() => Promise.reject(new TypeError('Failed to fetch'))))
    await expect(voiceStatus()).rejects.toMatchObject({ status: 0, message: 'The Console didn’t answer.' })
  })

  it('is off with a plain reason in the demo (fixtures) and never fetches there', async () => {
    expect(voiceOffReason()).toBeNull()
    vi.stubEnv('VITE_USE_FIXTURES', '1')
    const calls = stubFetch(() => json(STATUS))
    expect(voiceOffReason()).toBe('Voice is off in the demo.')
    await expect(voiceStatus()).rejects.toMatchObject({ reason: 'demo', message: 'Voice is off in the demo.' })
    expect(calls).toEqual([])
  })
})
