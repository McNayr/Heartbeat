/**
 * The microphone for a voice conversation (design part 3, "Browser"): `getUserMedia` with echo cancellation on, a
 * level meter (Web Audio analyser) for pause detection, and `MediaRecorder` for the audio. Each turn is recorded as
 * a whole new file, so every upload has its own header. `release` lets go of the microphone.
 */
import { MicProblem, type MicLike } from './session'

/** Formats faster-whisper reads, best first (Chromium and Firefox: WebM/Ogg Opus; Safari: MP4). */
const FORMATS = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4']
const NO_MIC = 'This browser can’t use the microphone on this page.'

type AudioContextClass = typeof AudioContext

function pickFormat(): string {
  const supported = (type: string) => {
    try {
      return MediaRecorder.isTypeSupported(type)
    } catch {
      return false
    }
  }
  return FORMATS.find(supported) ?? ''
}

class BrowserMic implements MicLike {
  private readonly stream: MediaStream
  private readonly context: AudioContext
  private readonly analyser: AnalyserNode
  private readonly samples: Float32Array<ArrayBuffer>
  private readonly format: string
  private recorder: MediaRecorder | null = null
  private chunks: Blob[] = []
  private released = false

  constructor(stream: MediaStream, context: AudioContext, analyser: AnalyserNode) {
    this.stream = stream
    this.context = context
    this.analyser = analyser
    this.samples = new Float32Array(analyser.fftSize)
    this.format = pickFormat()
  }

  level(): number {
    if (this.released) return 0
    this.analyser.getFloatTimeDomainData(this.samples)
    let sum = 0
    for (const s of this.samples) sum += s * s
    return Math.sqrt(sum / this.samples.length)
  }

  start(): void {
    if (this.released) return
    this.cancel()
    const recorder = new MediaRecorder(this.stream, this.format ? { mimeType: this.format } : {})
    const chunks: Blob[] = []
    recorder.ondataavailable = (e) => {
      if (e.data.size) chunks.push(e.data)
    }
    this.recorder = recorder
    this.chunks = chunks
    recorder.start(250)
  }

  stop(): Promise<Blob | null> {
    const recorder = this.recorder
    this.recorder = null
    if (!recorder || recorder.state === 'inactive') return Promise.resolve(null)
    const chunks = this.chunks
    return new Promise((resolve) => {
      recorder.onstop = () => resolve(new Blob(chunks, { type: recorder.mimeType || this.format || chunks[0]?.type || '' }))
      recorder.stop()
    })
  }

  cancel(): void {
    const recorder = this.recorder
    this.recorder = null
    this.chunks = []
    if (!recorder) return
    recorder.ondataavailable = null
    recorder.onstop = null
    if (recorder.state !== 'inactive') recorder.stop()
  }

  release(): void {
    if (this.released) return
    this.cancel()
    this.released = true
    for (const track of this.stream.getTracks()) track.stop()
    void this.context.close().catch(() => undefined)
  }
}

/** Opens the microphone; call it from the click, so the sound meter may start. */
export async function openMic(): Promise<MicLike> {
  const media = typeof navigator === 'undefined' ? undefined : navigator.mediaDevices
  const Context: AudioContextClass | undefined = typeof window === 'undefined' ? undefined : (window.AudioContext ?? (window as unknown as { webkitAudioContext?: AudioContextClass }).webkitAudioContext)
  if (!media?.getUserMedia || typeof MediaRecorder === 'undefined' || !Context) throw new MicProblem(NO_MIC)
  const context = new Context() // before the first await: made in the click, so the browser lets it run
  void context.resume().catch(() => undefined)
  let stream: MediaStream
  try {
    stream = await media.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } })
  } catch (e) {
    void context.close().catch(() => undefined)
    throw e
  }
  const analyser = context.createAnalyser()
  analyser.fftSize = 2048
  context.createMediaStreamSource(stream).connect(analyser)
  return new BrowserMic(stream, context, analyser)
}
