import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { VoiceError, type Transcript, type VoiceStatus } from '../../api/voice'
import { MicProblem, VoiceSession, type MicLike, type VoiceDeps, type VoiceHandlers, type VoiceView } from './session'

const READY: VoiceStatus = {
  ready: true,
  reason: null,
  listen: { installed: true, engine: 'faster-whisper', model: 'base', language: null, state: 'ready', downloaded: true, download_mb: 145, error: null },
  speak: { installed: true, engine: 'edge-tts', voice: 'en-US-AriaNeural', needs_internet: true },
  notes: [],
  limits: { max_upload_bytes: 10485760, max_seconds: 120, max_speak_chars: 2000 },
}
const withListen = (listen: Partial<VoiceStatus['listen']>, over: Partial<VoiceStatus> = {}): VoiceStatus => ({ ...READY, ...over, listen: { ...READY.listen, ...listen } })

class FakeMic implements MicLike {
  levelNow = 0.003
  recording = false
  starts = 0
  cancels = 0
  released = false
  level() {
    return this.levelNow
  }
  start() {
    this.recording = true
    this.starts++
  }
  stop() {
    this.recording = false
    return Promise.resolve(new Blob(['x'.repeat(4000)], { type: 'audio/webm' }))
  }
  cancel() {
    this.recording = false
    this.cancels++
  }
  release() {
    this.released = true
    this.recording = false
  }
}

const heardText = (text: string): Transcript => ({ text, language: 'en', duration_s: 1.4, dropped: false })

function setup(over: Partial<VoiceDeps> = {}, handlers: Partial<VoiceHandlers> = {}) {
  const mic = new FakeMic()
  let finishPlaying: (() => void) | null = null
  let playSignal: AbortSignal | null = null
  const deps = {
    status: vi.fn(() => Promise.resolve(READY)),
    prepare: vi.fn(() => Promise.resolve(withListen({ state: 'loading' }))),
    openMic: vi.fn(() => Promise.resolve(mic as MicLike)),
    transcribe: vi.fn((_audio: Blob) => Promise.resolve(heardText('Plan my week.'))),
    speak: vi.fn((_text: string, _signal: AbortSignal) => Promise.resolve(new Blob(['mp3'], { type: 'audio/mpeg' }))),
    play: vi.fn(
      (_audio: Blob, signal: AbortSignal) =>
        new Promise<void>((resolve) => {
          playSignal = signal
          finishPlaying = resolve
          signal.addEventListener('abort', () => resolve())
        }),
    ),
    ...over,
  }
  const heard: string[] = []
  const views: VoiceView[] = []
  const session = new VoiceSession(deps, {
    heard: (t) => {
      heard.push(t)
    },
    change: (v) => views.push(v),
    ...handlers,
  })
  return {
    session,
    deps,
    mic,
    heard,
    views,
    phase: () => session.view.phase,
    finishPlaying: () => finishPlaying?.(),
    playSignal: () => playSignal,
  }
}

/** Lets pending promises run, then moves the clock. */
async function advance(ms: number) {
  await vi.advanceTimersByTimeAsync(ms)
}

async function talk(mic: FakeMic, ms = 800, pause = 1300) {
  mic.levelNow = 0.12
  await advance(ms)
  mic.levelNow = 0.003
  await advance(pause)
}

beforeEach(() => {
  vi.useFakeTimers()
})
afterEach(() => {
  vi.useRealTimers()
})

describe('VoiceSession: starting', () => {
  it('asks for the microphone first, then listens', async () => {
    const s = setup()
    await s.session.start()
    expect(s.deps.openMic).toHaveBeenCalledTimes(1)
    expect(vi.mocked(s.deps.openMic).mock.invocationCallOrder[0]!).toBeLessThan(vi.mocked(s.deps.status).mock.invocationCallOrder[0]!)
    expect(s.phase()).toBe('listening')
    expect(s.mic.recording).toBe(true)
  })

  it('gets voice ready first when the listening model is not loaded, and says how big the download is', async () => {
    const s = setup({
      status: vi.fn().mockResolvedValueOnce(withListen({ state: 'idle', downloaded: false })).mockResolvedValueOnce(withListen({ state: 'loading' })).mockResolvedValue(READY),
    })
    const started = s.session.start()
    await advance(0)
    expect(s.session.view).toEqual({ phase: 'starting', message: 'Getting voice ready… (a one-time download of about 145 MB)' })
    expect(s.deps.prepare).toHaveBeenCalledTimes(1)
    expect(s.mic.recording).toBe(false)
    await advance(2500)
    await started
    expect(s.phase()).toBe('listening')
  })

  it('says once when Hermes is set to other voices: the Console uses the free ones', async () => {
    const note = 'Hermes is set to speak with a paid voice service, but the Console always uses the free Microsoft voice.'
    const s = setup({ status: vi.fn(() => Promise.resolve({ ...READY, notes: [note] })) })
    await s.session.start()
    expect(s.session.view).toEqual({ phase: 'listening', message: note })
    await talk(s.mic)
    s.session.reply(null)
    expect(s.session.view).toEqual({ phase: 'listening', message: null })
  })

  it('says why when the microphone is blocked', async () => {
    const s = setup({ openMic: vi.fn(() => Promise.reject(new DOMException('Permission denied', 'NotAllowedError'))) })
    await s.session.start()
    expect(s.session.view).toEqual({ phase: 'error', message: 'The microphone is blocked. Allow it for this page in the browser, then click again.' })
  })

  it.each([
    [new DOMException('', 'NotFoundError'), 'No microphone was found.'],
    [new DOMException('', 'NotReadableError'), 'The microphone is busy in another app.'],
    [new MicProblem('This browser can’t use the microphone on this page.'), 'This browser can’t use the microphone on this page.'],
  ])('says why when the microphone cannot open (%s)', async (problem, message) => {
    const s = setup({ openMic: vi.fn(() => Promise.reject(problem)) })
    await s.session.start()
    expect(s.session.view).toEqual({ phase: 'error', message })
  })

  it('says why when voice is not ready on this computer, and lets go of the mic', async () => {
    const s = setup({ status: vi.fn(() => Promise.resolve({ ...READY, ready: false, reason: 'The voice add-on isn’t installed yet. Restart the Console while online to add it.' })) })
    await s.session.start()
    expect(s.session.view).toEqual({ phase: 'error', message: 'The voice add-on isn’t installed yet. Restart the Console while online to add it.' })
    expect(s.mic.released).toBe(true)
  })

  it('says why when the listening model could not load', async () => {
    const s = setup({
      status: vi.fn().mockResolvedValueOnce(withListen({ state: 'idle' })).mockResolvedValue(withListen({ state: 'error', error: 'Voice couldn’t get ready: the listening model needs the internet once, to download.' })),
    })
    const started = s.session.start()
    await advance(1500)
    await started
    expect(s.session.view).toEqual({ phase: 'error', message: 'Voice couldn’t get ready: the listening model needs the internet once, to download.' })
    expect(s.mic.released).toBe(true)
  })
})

describe('VoiceSession: his turn', () => {
  it('sends his words when a pause ends his turn', async () => {
    const s = setup()
    await s.session.start()
    s.mic.levelNow = 0.12
    await advance(400)
    expect(s.phase()).toBe('hearing')
    s.mic.levelNow = 0.003
    await advance(1300)
    expect(s.deps.transcribe).toHaveBeenCalledTimes(1)
    expect(s.heard).toEqual(['Plan my week.'])
    expect(s.phase()).toBe('thinking')
    expect(s.mic.recording).toBe(false)
  })

  it('listens again, sending nothing, when nothing real was heard', async () => {
    const s = setup({ transcribe: vi.fn(() => Promise.resolve({ text: '', language: null, duration_s: 1, dropped: true })) })
    await s.session.start()
    await talk(s.mic)
    expect(s.heard).toEqual([])
    expect(s.phase()).toBe('listening')
    expect(s.mic.starts).toBe(2)
  })

  it('listens again when his words could not be sent', async () => {
    const s = setup({}, { heard: () => Promise.resolve(false) })
    await s.session.start()
    await talk(s.mic)
    expect(s.phase()).toBe('listening')
    expect(s.mic.starts).toBe(2)
  })

  it('keeps thinking while his words go out', async () => {
    let answer!: (sent: boolean) => void
    const s = setup({}, { heard: () => new Promise<boolean>((resolve) => (answer = resolve)) })
    await s.session.start()
    await talk(s.mic)
    expect(s.phase()).toBe('thinking')
    answer(true)
    await advance(0)
    expect(s.phase()).toBe('thinking')
  })

  it('says it did not catch that when hearing fails, and listens again', async () => {
    const s = setup({ transcribe: vi.fn(() => Promise.reject(new VoiceError(400, 'That recording couldn’t be read.', 'bad_audio'))) })
    await s.session.start()
    await talk(s.mic)
    expect(s.session.view).toEqual({ phase: 'listening', message: 'I didn’t catch that. Please say it again.' })
  })

  it('stops with the reason when listening is not ready (503)', async () => {
    const s = setup({ transcribe: vi.fn(() => Promise.reject(new VoiceError(503, 'Voice couldn’t get ready: the listening model needs the internet once, to download.', 'not_ready'))) })
    await s.session.start()
    await talk(s.mic)
    expect(s.session.view).toEqual({ phase: 'error', message: 'Voice couldn’t get ready: the listening model needs the internet once, to download.' })
    expect(s.mic.released).toBe(true)
  })

  it('starts a fresh recording after a long quiet, so nothing piles up', async () => {
    const s = setup()
    await s.session.start()
    await advance(31_000)
    expect(s.mic.cancels).toBe(1)
    expect(s.mic.starts).toBe(2)
    expect(s.phase()).toBe('listening')
  })

  it('does not listen while the chat works, and pauses while he types', async () => {
    const s = setup()
    await s.session.start()
    s.session.setBusy(true)
    expect(s.phase()).toBe('thinking')
    expect(s.mic.recording).toBe(false)
    await talk(s.mic)
    expect(s.deps.transcribe).not.toHaveBeenCalled()
    s.session.setBusy(false)
    s.session.reply(null)
    expect(s.phase()).toBe('listening')
    s.session.setTyping(true)
    expect(s.phase()).toBe('paused')
    expect(s.mic.recording).toBe(false)
    await talk(s.mic)
    expect(s.deps.transcribe).not.toHaveBeenCalled()
    s.session.setTyping(false)
    expect(s.phase()).toBe('listening')
    expect(s.mic.recording).toBe(true)
  })
})

describe('VoiceSession: her turn', () => {
  it('speaks her reply, then listens again', async () => {
    const s = setup()
    await s.session.start()
    await talk(s.mic)
    s.session.reply('Your week is clear.')
    await advance(0)
    expect(s.deps.speak).toHaveBeenCalledWith('Your week is clear.', expect.any(AbortSignal))
    expect(s.phase()).toBe('speaking')
    expect(s.mic.recording).toBe(false)
    s.finishPlaying()
    await advance(0)
    expect(s.phase()).toBe('listening')
    expect(s.mic.recording).toBe(true)
  })

  it('stops talking when he talks over her, and his turn has already started', async () => {
    const s = setup()
    await s.session.start()
    await talk(s.mic)
    s.session.reply('Here is a long answer about the week.')
    await advance(100)
    s.mic.levelNow = 0.3
    await advance(450)
    expect(s.playSignal()?.aborted).toBe(true)
    expect(s.phase()).toBe('hearing')
    expect(s.mic.recording).toBe(true)
    s.mic.levelNow = 0.003
    await advance(1300)
    expect(s.deps.transcribe).toHaveBeenCalledTimes(2)
  })

  it('keeps talking over her own voice coming back from the speakers', async () => {
    const s = setup()
    await s.session.start()
    await talk(s.mic)
    s.session.reply('Here is a long answer about the week.')
    await advance(100)
    s.mic.levelNow = 0.05
    await advance(3000)
    expect(s.playSignal()?.aborted).toBe(false)
    expect(s.phase()).toBe('speaking')
  })

  it('stops talking on a click or on typing, and listens', async () => {
    const s = setup()
    await s.session.start()
    s.session.reply('Here is a long answer.')
    await advance(0)
    expect(s.phase()).toBe('speaking')
    s.session.stopSpeaking()
    await advance(0)
    expect(s.playSignal()?.aborted).toBe(true)
    expect(s.phase()).toBe('listening')
  })

  it('keeps going when her voice cannot be fetched: the reply is on screen', async () => {
    const s = setup({ speak: vi.fn(() => Promise.reject(new VoiceError(502, 'The free voice service couldn’t be reached. Check the internet connection.', 'offline'))) })
    await s.session.start()
    s.session.reply('Your week is clear.')
    await advance(0)
    expect(s.session.view).toEqual({ phase: 'listening', message: 'I couldn’t say that out loud: the free voice service couldn’t be reached. Check the internet connection.' })
  })

  it('listens again for a turn with no reply to say', async () => {
    const s = setup()
    await s.session.start()
    await talk(s.mic)
    expect(s.phase()).toBe('thinking')
    s.session.reply(null)
    expect(s.phase()).toBe('listening')
    expect(s.deps.speak).not.toHaveBeenCalled()
  })
})

describe('VoiceSession: approvals', () => {
  it('says once that she needs his OK, and does not listen until it is answered', async () => {
    const s = setup()
    await s.session.start()
    await talk(s.mic)
    s.session.setBusy(true)
    s.session.needApproval()
    await advance(0)
    s.session.needApproval() // the chat says so again while the same OK waits
    await advance(0)
    expect(s.deps.speak).toHaveBeenCalledTimes(1)
    expect(s.deps.speak).toHaveBeenCalledWith('I need your OK on screen.', expect.any(AbortSignal))
    expect(s.phase()).toBe('approval')
    s.finishPlaying()
    await advance(0)
    expect(s.phase()).toBe('approval')
    expect(s.mic.recording).toBe(false)
    await talk(s.mic)
    expect(s.deps.transcribe).toHaveBeenCalledTimes(1)
    s.session.approvalDone()
    expect(s.phase()).toBe('thinking') // the turn goes on
    s.session.setBusy(false)
    s.session.reply('Done, the build folder is gone.')
    await advance(0)
    expect(s.phase()).toBe('speaking')
  })

  it('does not cut off her reply when the OK is answered meanwhile', async () => {
    const s = setup()
    await s.session.start()
    s.session.needApproval()
    await advance(0)
    s.finishPlaying()
    await advance(0)
    s.session.reply('Done, the build folder is gone.')
    await advance(0)
    s.session.approvalDone()
    await advance(0)
    expect(s.playSignal()?.aborted).toBe(false)
    expect(s.phase()).toBe('speaking')
    s.finishPlaying()
    await advance(0)
    expect(s.phase()).toBe('listening')
  })

  it('does not listen after a reply while an OK still waits on screen', async () => {
    const s = setup()
    await s.session.start()
    s.session.needApproval()
    await advance(0)
    s.finishPlaying()
    await advance(0)
    s.session.reply('The run stopped before your answer.')
    await advance(0)
    expect(s.phase()).toBe('speaking')
    s.finishPlaying()
    await advance(0)
    expect(s.phase()).toBe('approval')
    expect(s.mic.recording).toBe(false)
    s.session.approvalDone()
    expect(s.phase()).toBe('listening')
  })
})

describe('VoiceSession: ending', () => {
  it('lets go of the microphone and stops her when the conversation ends', async () => {
    const s = setup()
    await s.session.start()
    s.session.reply('A long answer.')
    await advance(0)
    s.session.end()
    expect(s.mic.released).toBe(true)
    expect(s.playSignal()?.aborted).toBe(true)
    expect(s.session.view).toEqual({ phase: 'off', message: null })
  })

  it('drops what was being heard when the conversation ends meanwhile', async () => {
    let answer!: (t: Transcript) => void
    const s = setup({ transcribe: vi.fn(() => new Promise<Transcript>((resolve) => (answer = resolve))) })
    await s.session.start()
    await talk(s.mic)
    expect(s.phase()).toBe('transcribing')
    s.session.end()
    answer(heardText('Too late.'))
    await advance(0)
    expect(s.heard).toEqual([])
    expect(s.phase()).toBe('off')
  })

  it('can start again after an error', async () => {
    const s = setup({ openMic: vi.fn().mockRejectedValueOnce(new DOMException('', 'NotAllowedError')).mockResolvedValue(new FakeMic()) })
    await s.session.start()
    expect(s.phase()).toBe('error')
    await s.session.start()
    expect(s.phase()).toBe('listening')
  })
})
