/**
 * One voice conversation with the Chief of Staff (design part 3): open the mic, listen until a pause ends his turn,
 * hand his words to the chat, speak her reply, listen again. Talking over her or a click stops her; approvals stay
 * buttons, and while one waits she says once that she needs his OK and stops listening.
 *
 * Every outside thing is a dependency (`VoiceDeps`): the mic, the backend's status/transcribe/speak, the audio
 * player. useVoiceChat wires the real ones and tells the session what the chat does (busy, typing, approvals,
 * replies). Timers are the global ones, so tests drive them with fake timers.
 */
import { VoiceError, type Transcript, type VoiceStatus } from '../../api/voice'
import { TurnTaking, type TurnOptions } from './turnTaking'

export type VoicePhase =
  | 'off'
  | 'starting' // asking for the mic, getting voice ready
  | 'listening' // waiting for him to talk
  | 'hearing' // he is talking
  | 'paused' // he is typing
  | 'transcribing' // his words are being worked out
  | 'thinking' // the chat is working on a turn
  | 'speaking' // she is talking
  | 'approval' // a run waits for his OK on screen
  | 'error' // stopped: `message` says why

export interface VoiceView {
  phase: VoicePhase
  /** One plain sentence: why voice stopped, what "getting ready" waits for, or a short heads-up while listening. */
  message: string | null
}

/** The microphone: its level now, and recordings of what it hears. */
export interface MicLike {
  /** The loudness now, 0..1 (RMS). */
  level(): number
  /** Starts a new recording (dropping one in progress). */
  start(): void
  /** Ends the recording and gives it back (null: none was running). */
  stop(): Promise<Blob | null>
  /** Ends the recording and throws it away. */
  cancel(): void
  /** Lets go of the microphone. */
  release(): void
}

export interface VoiceDeps {
  status(): Promise<VoiceStatus>
  prepare(): Promise<VoiceStatus>
  openMic(): Promise<MicLike>
  transcribe(audio: Blob): Promise<Transcript>
  speak(text: string, signal: AbortSignal): Promise<Blob>
  /** Plays the audio; resolves when it ends, or at once when `signal` aborts. */
  play(audio: Blob, signal: AbortSignal): Promise<void>
}

export interface VoiceHandlers {
  /** His words, to send to the chat; may answer whether they went (false: it listens again). */
  heard(text: string): void | Promise<boolean>
  change(view: VoiceView): void
  /**
   * True while she is about to say, or is saying, a reply, and while he is being heard or his words are on their way
   * to the chat: nothing queued should start a turn meanwhile.
   */
  hold?(held: boolean): void
}

/** A microphone problem the browser does not name with a DOMException. */
export class MicProblem extends Error {
  constructor(message: string) {
    super(message)
    this.name = 'MicProblem'
  }
}

const TICK_MS = 50
const POLL_MS = 1_000
/** A recording with nothing said for this long starts over, so a quiet room never piles up audio. */
const FRESH_RECORDING_MS = 30_000
/** The longest the queue is held for an answer from the server (his words as text, her voice); the wait goes on. */
const HOLD_LIMIT_MS = 120_000
const APPROVAL_NOTICE = 'I need your OK on screen.'
const DIDNT_CATCH = 'I didn’t catch that. Please say it again.'
const NOT_READY = 'Voice isn’t ready on this computer.'

/** One plain sentence for a microphone that would not open. */
export function micProblemText(e: unknown): string {
  if (e instanceof MicProblem) return e.message
  const name = e instanceof Error || e instanceof DOMException ? e.name : ''
  switch (name) {
    case 'NotAllowedError':
    case 'SecurityError':
      return 'The microphone is blocked. Allow it for this page in the browser, then click again.'
    case 'NotFoundError':
    case 'OverconstrainedError':
      return 'No microphone was found.'
    case 'NotReadableError':
    case 'AbortError':
      return 'The microphone is busy in another app.'
    default:
      return 'The microphone couldn’t be opened.'
  }
}

function readyNote(status: VoiceStatus): string {
  const mb = status.listen.download_mb
  return !status.listen.downloaded && mb ? `Getting voice ready… (a one-time download of about ${mb} MB)` : 'Getting voice ready…'
}

const describe = (e: unknown) => (e instanceof Error ? e.message : String(e))
const lowerFirst = (text: string) => (text ? text[0]!.toLowerCase() + text.slice(1) : text)
const sleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms))

export class VoiceSession {
  view: VoiceView = { phase: 'off', message: null }
  private readonly deps: VoiceDeps
  private readonly handlers: VoiceHandlers
  private readonly turn: TurnTaking
  private mic: MicLike | null = null
  private ticker: ReturnType<typeof setInterval> | null = null
  /** Her speech in progress. */
  private talk: AbortController | null = null
  /** Bumped by every start and end: answers that belong to an older conversation are dropped. */
  private run = 0
  private recordingSince = 0
  private busy = false
  private typing = false
  private approval = false
  /** A turn ran and its reply has not been handed over yet. */
  private replyDue = false
  private held = false
  /** His words are being given to the chat. */
  private handingOver = false
  /** An OK was asked for while he had the turn: say so when his turn is over. */
  private noticeDue = false
  /** His last words could not be worked out: said each time it listens, until he talks again, types instead, or voice stops. */
  private missed = false
  private holdTimer: ReturnType<typeof setTimeout> | null = null
  /** The server took too long: the queue is no longer held for this wait. */
  private holdLapsed = false

  constructor(deps: VoiceDeps, handlers: VoiceHandlers, options: { turn?: Partial<TurnOptions> } = {}) {
    this.deps = deps
    this.handlers = handlers
    this.turn = new TurnTaking(options.turn)
  }

  /** In a conversation (not off, not stopped by an error). */
  get active(): boolean {
    return this.view.phase !== 'off' && this.view.phase !== 'error'
  }

  /** The first click: ask for the mic (the browser asks him), get voice ready, then listen. */
  async start(): Promise<void> {
    if (this.active) return
    const run = ++this.run
    this.set('starting', 'Getting voice ready…')
    let notes: string | null = null
    let mic: MicLike
    try {
      mic = await this.deps.openMic()
    } catch (e) {
      if (run === this.run) this.fail(micProblemText(e))
      return
    }
    if (run !== this.run) return mic.release()
    this.mic = mic
    try {
      let status = await this.deps.status()
      if (run !== this.run) return
      if (!status.ready) return this.fail(status.reason ?? NOT_READY)
      if (status.listen.state !== 'ready') this.set('starting', readyNote(status))
      while (status.listen.state === 'idle' || status.listen.state === 'loading') {
        status = status.listen.state === 'idle' ? await this.deps.prepare() : (await sleep(POLL_MS), await this.deps.status())
        if (run !== this.run) return
      }
      if (status.listen.state === 'error') return this.fail(status.listen.error ?? NOT_READY)
      // Hermes set to other (paid) voices: say once that the Console uses the free ones
      notes = status.notes.join(' ') || null
    } catch (e) {
      if (run === this.run) this.fail(describe(e))
      return
    }
    this.listen(notes)
  }

  /** Ends the conversation: stops her, stops listening and lets go of the microphone. */
  end(): void {
    this.run++
    this.approval = false
    this.stopAll()
    this.set('off', null)
  }

  /** The chat is working on a turn (from any source): no listening until it is done, but what he is saying is kept. */
  setBusy(busy: boolean): void {
    this.busy = busy
    if (!busy) return
    this.replyDue = true
    this.publishHold()
    if (!this.active) return
    if (this.view.phase === 'speaking') this.silence()
    if (['listening', 'paused', 'speaking'].includes(this.view.phase)) {
      this.stopTicker()
      this.mic?.cancel()
      this.set('thinking', null)
    }
  }

  /** He is typing: typing stops her, and listening pauses until the message box is empty again. */
  setTyping(typing: boolean): void {
    const was = this.typing
    this.typing = typing
    if (was === typing || !this.active) return
    if (typing) {
      if (this.view.phase === 'speaking') this.silence()
      if (['listening', 'hearing', 'speaking'].includes(this.view.phase)) {
        this.stopTicker()
        this.mic?.cancel()
        this.set('paused', null)
      }
    } else if (this.view.phase === 'paused') {
      this.listen()
    }
  }

  /** He sent a message he typed: what was not understood is not asked for again. Not for queued messages going out. */
  typedSent(): void {
    this.missed = false
  }

  /** The turn ended: say her reply (already shortened for speaking), then listen; null listens again. */
  reply(text: string | null): void {
    this.replyDue = false
    // while he has the turn she does not talk over him: the reply is on screen
    if (this.active && !this.hisTurn) {
      if (text) void this.say(text, 'listen')
      else if (this.view.phase === 'thinking') this.listen()
    }
    this.publishHold()
  }

  /** A run waits for his OK: say so once, and stop listening until approvalDone. */
  needApproval(): void {
    if (!this.active || this.approval) return
    this.approval = true
    if (this.hisTurn) this.noticeDue = true
    else void this.say(APPROVAL_NOTICE, 'approval')
  }

  approvalDone(): void {
    if (!this.approval) return
    this.approval = false
    this.noticeDue = false
    // only the notice gives way: a reply she is saying goes on, and listening follows it
    if (!this.active || this.view.phase !== 'approval') return
    this.silence()
    if (this.busy) this.set('thinking', null)
    else this.listen()
  }

  /** A click or typing while she talks: she stops, and it listens. */
  stopSpeaking(): void {
    if (!this.talk) return
    this.silence()
    if (this.view.phase === 'speaking') this.listen()
  }

  // ------------------------------------------------------------------ inside

  private set(phase: VoicePhase, message: string | null): void {
    if (this.view.phase === phase && this.view.message === message) return
    if (this.view.phase !== phase) this.stopHoldLimit()
    this.view = { phase, message }
    this.publishHold()
    this.handlers.change(this.view)
  }

  /** He is being heard, or his words are being worked out. */
  private get hisTurn(): boolean {
    return this.view.phase === 'hearing' || this.view.phase === 'transcribing'
  }

  private publishHold(): void {
    const waiting = (this.view.phase === 'speaking' || this.hisTurn) && !this.holdLapsed
    const held = this.active && (this.replyDue || this.handingOver || waiting)
    if (held === this.held) return
    this.held = held
    this.handlers.hold?.(held)
  }

  /** Starts the longest wait for the server that still holds the queue. */
  private startHoldLimit(): void {
    this.stopHoldLimit()
    this.holdTimer = setTimeout(() => {
      this.holdLapsed = true
      this.publishHold()
    }, HOLD_LIMIT_MS)
  }

  private stopHoldLimit(): void {
    if (this.holdTimer !== null) clearTimeout(this.holdTimer)
    this.holdTimer = null
    this.holdLapsed = false
  }

  private fail(message: string): void {
    this.stopAll()
    this.set('error', message)
  }

  private stopAll(): void {
    this.replyDue = false
    this.noticeDue = false
    this.missed = false
    this.stopTicker()
    this.silence()
    this.mic?.release()
    this.mic = null
  }

  private stopTicker(): void {
    if (this.ticker !== null) clearInterval(this.ticker)
    this.ticker = null
  }

  /** Stops her speech, if any. */
  private silence(): void {
    this.talk?.abort()
    this.talk = null
  }

  private listen(message: string | null = null): void {
    const mic = this.mic
    if (!this.active || !mic) return
    this.stopTicker()
    if (this.noticeDue) return this.sayDueNotice()
    if (this.approval || this.busy || this.typing) {
      mic.cancel()
      this.set(this.approval ? 'approval' : this.busy ? 'thinking' : 'paused', null)
      return
    }
    mic.start()
    this.recordingSince = Date.now()
    this.turn.reset('listening', this.recordingSince)
    // said only now: while a turn runs nothing listens, so "say it again" would be lost too
    const note = [this.missed ? DIDNT_CATCH : null, message].filter(Boolean).join(' ') || null
    this.set('listening', note)
    this.ticker = setInterval(() => this.tickListening(), TICK_MS)
  }

  private sayDueNotice(): void {
    this.noticeDue = false
    void this.say(APPROVAL_NOTICE, 'approval')
  }

  private tickListening(): void {
    const mic = this.mic
    if (!mic) return
    const now = Date.now()
    const event = this.turn.push(mic.level(), now)
    if (event === 'speech') {
      this.set('hearing', null)
    } else if (event === 'end') {
      this.stopTicker()
      void this.finishTurn()
    } else if (!this.turn.started && now - this.recordingSince >= FRESH_RECORDING_MS) {
      mic.cancel()
      mic.start()
      this.recordingSince = now
    }
  }

  /** A pause ended his turn: his words go to the chat (nothing real heard: listen again). */
  private async finishTurn(): Promise<void> {
    const run = this.run
    const mic = this.mic
    if (!mic) return
    // he has talked again: an earlier miss is no longer news
    this.missed = false
    this.set('transcribing', null)
    this.startHoldLimit()
    let text: string
    try {
      const audio = await mic.stop()
      if (run !== this.run) return
      if (!audio?.size) return this.listen()
      text = (await this.deps.transcribe(audio)).text.trim()
    } catch (e) {
      if (run !== this.run) return
      if (e instanceof VoiceError && e.status === 503) return this.fail(e.message)
      this.missed = true
      return this.listen()
    }
    if (run !== this.run) return
    if (!text) return this.listen()
    // held until the chat has his words: only then may something queued go
    this.handingOver = true
    this.set('thinking', null)
    let answer: void | boolean | Promise<boolean>
    try {
      answer = this.handlers.heard(text)
    } catch {
      answer = false
    }
    this.handingOver = false
    this.publishHold()
    if (this.noticeDue) this.sayDueNotice()
    let sent: boolean | void
    try {
      sent = await answer
    } catch {
      sent = false
    }
    // not sent (and no turn started): listen again
    if (sent === false && run === this.run && this.view.phase === 'thinking' && !this.busy) this.listen()
  }

  /** Says `text`; then listens (a reply), or keeps waiting for his OK (the approval notice). */
  private async say(text: string, then: 'listen' | 'approval'): Promise<void> {
    const run = this.run
    this.stopTicker()
    this.mic?.cancel()
    this.silence()
    const talk = new AbortController()
    this.talk = talk
    this.set(then === 'approval' ? 'approval' : 'speaking', null)
    if (then === 'listen') this.startHoldLimit()
    let failure: string | null = null
    try {
      const audio = await this.deps.speak(text, talk.signal)
      if (talk.signal.aborted || run !== this.run) return
      // her voice is here: the queue stays held for as long as she talks
      this.stopHoldLimit()
      this.publishHold()
      if (then === 'listen') {
        // he can talk over her: watch the mic with the higher bar
        this.turn.reset('speaking', Date.now())
        this.ticker = setInterval(() => this.tickSpeaking(), TICK_MS)
      }
      await this.deps.play(audio, talk.signal)
    } catch (e) {
      if (talk.signal.aborted || run !== this.run) return
      failure = `I couldn’t say that out loud: ${lowerFirst(describe(e))}`
    } finally {
      if (this.talk === talk) this.talk = null
    }
    if (talk.signal.aborted || run !== this.run) return
    this.stopTicker()
    if (then === 'listen') this.listen(failure)
  }

  private tickSpeaking(): void {
    const mic = this.mic
    if (!mic || this.turn.push(mic.level(), Date.now()) !== 'barge') return
    // he talks over her: she stops, and his turn has already started
    this.stopTicker()
    this.silence()
    mic.start()
    this.recordingSince = Date.now()
    this.turn.heard(this.recordingSince)
    this.set('hearing', null)
    this.ticker = setInterval(() => this.tickListening(), TICK_MS)
  }
}
