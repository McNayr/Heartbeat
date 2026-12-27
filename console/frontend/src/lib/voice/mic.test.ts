import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MicProblem } from './session'
import { openMic } from './mic'

/** Browser media fakes, kept in this file (src/test/setup.ts stays as it is). */
class FakeTrack {
  stopped = false
  stop() {
    this.stopped = true
  }
}
class FakeStream {
  tracks = [new FakeTrack()]
  getTracks() {
    return this.tracks
  }
}
let samples = new Float32Array(2048)
class FakeAnalyser {
  fftSize = 2048
  getFloatTimeDomainData(buf: Float32Array) {
    buf.set(samples.subarray(0, buf.length))
  }
}
class FakeAudioContext {
  static made: FakeAudioContext[] = []
  closed = false
  resumed = false
  connected: unknown[] = []
  constructor() {
    FakeAudioContext.made.push(this)
  }
  createMediaStreamSource(stream: unknown) {
    return { connect: (node: unknown) => this.connected.push([stream, node]), disconnect: () => undefined }
  }
  createAnalyser() {
    return new FakeAnalyser()
  }
  resume() {
    this.resumed = true
    return Promise.resolve()
  }
  close() {
    this.closed = true
    return Promise.resolve()
  }
}
class FakeRecorder {
  static made: FakeRecorder[] = []
  static supported = new Set(['audio/webm;codecs=opus', 'audio/webm'])
  static isTypeSupported(type: string) {
    return FakeRecorder.supported.has(type)
  }
  state: 'inactive' | 'recording' = 'inactive'
  ondataavailable: ((e: { data: Blob }) => void) | null = null
  onstop: (() => void) | null = null
  readonly mimeType: string
  readonly stream: unknown
  constructor(stream: unknown, options: { mimeType?: string } = {}) {
    this.stream = stream
    this.mimeType = options.mimeType ?? ''
    FakeRecorder.made.push(this)
  }
  start(_timeslice?: number) {
    this.state = 'recording'
  }
  /** The test: the browser hands over some audio. */
  emit(bytes: string) {
    this.ondataavailable?.({ data: new Blob([bytes]) })
  }
  stop() {
    if (this.state === 'inactive') return
    this.state = 'inactive'
    this.emit('-end')
    queueMicrotask(() => this.onstop?.())
  }
}

let getUserMedia: ReturnType<typeof vi.fn>
beforeEach(() => {
  samples = new Float32Array(2048)
  FakeAudioContext.made = []
  FakeRecorder.made = []
  FakeRecorder.supported = new Set(['audio/webm;codecs=opus', 'audio/webm'])
  getUserMedia = vi.fn(() => Promise.resolve(new FakeStream()))
  vi.stubGlobal('navigator', { mediaDevices: { getUserMedia } })
  vi.stubGlobal('MediaRecorder', FakeRecorder)
  vi.stubGlobal('AudioContext', FakeAudioContext)
})
afterEach(() => {
  vi.unstubAllGlobals()
})

describe('openMic', () => {
  it('asks for the microphone with echo cancellation on', async () => {
    await openMic()
    expect(getUserMedia).toHaveBeenCalledWith({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } })
  })

  it('makes its sound meter before asking, so it works from the click', async () => {
    let contextsWhenAsked = -1
    getUserMedia.mockImplementation(() => {
      contextsWhenAsked = FakeAudioContext.made.length
      return Promise.resolve(new FakeStream())
    })
    await openMic()
    expect(contextsWhenAsked).toBe(1)
    expect(FakeAudioContext.made[0]!.resumed).toBe(true)
  })

  it('says so when this browser cannot use a microphone here', async () => {
    vi.stubGlobal('navigator', {})
    await expect(openMic()).rejects.toEqual(new MicProblem('This browser can’t use the microphone on this page.'))
    vi.stubGlobal('navigator', { mediaDevices: { getUserMedia } })
    vi.stubGlobal('MediaRecorder', undefined)
    await expect(openMic()).rejects.toBeInstanceOf(MicProblem)
    expect(getUserMedia).not.toHaveBeenCalled()
  })

  it('passes a refusal on, and closes the sound meter', async () => {
    const refusal = new DOMException('Permission denied', 'NotAllowedError')
    getUserMedia.mockRejectedValue(refusal)
    await expect(openMic()).rejects.toBe(refusal)
    expect(FakeAudioContext.made[0]!.closed).toBe(true)
  })

  it('reads the loudness as the RMS of the latest sound', async () => {
    const mic = await openMic()
    expect(mic.level()).toBe(0)
    samples = new Float32Array(2048).map((_, i) => (i % 2 ? -0.5 : 0.5))
    expect(mic.level()).toBeCloseTo(0.5, 5)
  })

  it('records each turn as a whole new file in the best format the browser has', async () => {
    const mic = await openMic()
    mic.start()
    expect(FakeRecorder.made).toHaveLength(1)
    expect(FakeRecorder.made[0]!.mimeType).toBe('audio/webm;codecs=opus')
    FakeRecorder.made[0]!.emit('hello')
    const first = await mic.stop()
    expect(first?.type).toBe('audio/webm;codecs=opus')
    expect(await first?.text()).toBe('hello-end')
    mic.start()
    expect(FakeRecorder.made).toHaveLength(2)
    FakeRecorder.made[1]!.emit('again')
    expect(await (await mic.stop())?.text()).toBe('again-end')
  })

  it('falls back to another format, or the browser’s own', async () => {
    FakeRecorder.supported = new Set(['audio/mp4'])
    let mic = await openMic()
    mic.start()
    expect(FakeRecorder.made.at(-1)!.mimeType).toBe('audio/mp4')
    FakeRecorder.supported = new Set()
    mic = await openMic()
    mic.start()
    expect(FakeRecorder.made.at(-1)!.mimeType).toBe('')
  })

  it('throws a cancelled recording away, and answers null with nothing recording', async () => {
    const mic = await openMic()
    expect(await mic.stop()).toBeNull()
    mic.start()
    FakeRecorder.made[0]!.emit('noise')
    mic.cancel()
    expect(FakeRecorder.made[0]!.state).toBe('inactive')
    expect(await mic.stop()).toBeNull()
  })

  it('drops the recording in progress when a new one starts', async () => {
    const mic = await openMic()
    mic.start()
    FakeRecorder.made[0]!.emit('old')
    mic.start()
    expect(FakeRecorder.made[0]!.state).toBe('inactive')
    FakeRecorder.made[1]!.emit('new')
    expect(await (await mic.stop())?.text()).toBe('new-end')
  })

  it('lets go of the microphone: stops recording, every track and the sound meter', async () => {
    const mic = await openMic()
    mic.start()
    const stream = getUserMedia.mock.results[0]!.value as Promise<FakeStream>
    mic.release()
    expect(FakeRecorder.made[0]!.state).toBe('inactive')
    expect((await stream).tracks.every((t) => t.stopped)).toBe(true)
    expect(FakeAudioContext.made[0]!.closed).toBe(true)
    expect(mic.level()).toBe(0)
  })
})
