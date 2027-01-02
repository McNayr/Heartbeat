/**
 * "Send feedback" in the top bar. The Console sends nothing and holds no token: "Open on GitHub" opens a filled-in
 * new issue in a new tab, where the person presses the last button.
 */
import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { createPortal } from 'react-dom'
import { useLocation } from 'react-router'
import { MessageSquarePlus } from 'lucide-react'
import { useHealth } from '../../api/queries'
import { cn } from '../../lib/cn'
import { KINDS, MAX_URL_LENGTH, buildReport, detectOs, feedbackRepo, issueUrl, pageName, type KindId } from './report'

type Done = 'opened' | 'copied' | 'copy-failed' | null

const DONE_TEXT: Record<Exclude<Done, null>, string> = {
  opened:
    'GitHub should now be open in a new tab. Sign in if it asks. You should see your text already filled in. Scroll down and press the button under it (GitHub may call it “Create” or “Submit new issue”). It is not public until you press that.',
  copied: 'Copied. Paste it into a message to the person who set up Heartbeat for you (hold Ctrl and press V; on a Mac, ⌘ and V).',
  'copy-failed': 'Could not copy. Select the text in the grey box with the mouse, then hold Ctrl and press C (on a Mac, ⌘ and C).',
}

const BUTTON = 'rounded-md border px-3 py-1.5 text-[12.5px] font-medium disabled:cursor-not-allowed disabled:opacity-50'

export function FeedbackButton() {
  const [open, setOpen] = useState(false)
  // Held here, not in the dialog, so closing it by accident loses nothing.
  const [kind, setKind] = useState<KindId>('broken')
  const [words, setWords] = useState('')
  const trigger = useRef<HTMLButtonElement>(null)

  const close = () => {
    setOpen(false)
    trigger.current?.focus()
  }

  return (
    <>
      <button
        ref={trigger}
        type="button"
        aria-haspopup="dialog"
        aria-label="Send feedback"
        title="Send feedback"
        onClick={() => setOpen(true)}
        className="flex h-[30px] shrink-0 items-center gap-1.5 rounded-md border border-line px-2 text-[12px] whitespace-nowrap text-fg-2 hover:border-line-strong hover:text-fg"
      >
        <MessageSquarePlus className="size-3.5" aria-hidden />
        <span className="hidden 2xl:inline">Send feedback</span>
      </button>
      {/* In the body: the top bar's blur would otherwise trap a fixed box inside the bar. */}
      {open && createPortal(<Dialog kind={kind} setKind={setKind} words={words} setWords={setWords} onClose={close} />, document.body)}
    </>
  )
}

interface DialogProps {
  kind: KindId
  setKind: (kind: KindId) => void
  words: string
  setWords: (words: string) => void
  onClose: () => void
}

function Dialog({ kind, setKind, words, setWords, onClose }: DialogProps) {
  const { pathname } = useLocation()
  const health = useHealth()
  const ref = useRef<HTMLDivElement>(null)
  const [done, setDone] = useState<Done>(null)

  useEffect(() => {
    ref.current?.querySelector<HTMLElement>('input:checked')?.focus()
  }, [])

  const repo = feedbackRepo()
  const report = buildReport({
    kind,
    words,
    page: pageName(pathname),
    version: health.data?.version || 'unknown',
    os: detectOs(window.navigator.userAgent),
  })
  const url = issueUrl(repo, report)
  const empty = !words.trim()
  const tooLong = url.length > MAX_URL_LENGTH

  const openOnGitHub = () => {
    window.open(url, '_blank', 'noopener,noreferrer')
    setDone('opened')
  }

  const copy = async () => {
    try {
      await window.navigator.clipboard.writeText(`${report.title}\n\n${report.body}`)
      setDone('copied')
    } catch {
      setDone('copy-failed')
    }
  }

  const onKeyDown = (e: KeyboardEvent) => {
    // Keys typed here must not switch pages or reach other panels.
    e.stopPropagation()
    if (e.key === 'Escape') {
      e.preventDefault()
      onClose()
      return
    }
    if (e.key !== 'Tab') return
    // A radio group is one Tab stop: its checked choice.
    const stops = Array.from(ref.current!.querySelectorAll<HTMLElement>('input, textarea, button')).filter(
      (el) => !(el as HTMLButtonElement).disabled && !(el instanceof HTMLInputElement && el.type === 'radio' && !el.checked),
    )
    const edge = e.shiftKey ? stops[0] : stops.at(-1)
    if (document.activeElement === edge || document.activeElement === ref.current) {
      e.preventDefault()
      ;(e.shiftKey ? stops.at(-1) : stops[0])?.focus()
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-scrim/60 px-4 pt-[6vh]"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) {
          e.preventDefault()
          onClose()
        }
      }}
    >
      <div
        ref={ref}
        role="dialog"
        aria-modal="true"
        aria-labelledby="hb-feedback-heading"
        tabIndex={-1}
        onKeyDown={onKeyDown}
        className="glass-strong flex max-h-[88vh] w-full max-w-[560px] flex-col gap-3 overflow-y-auto rounded-panel p-4 text-[12.5px] text-fg-2 outline-none anim-fade-up"
      >
        <div className="flex items-center justify-between gap-3">
          <h2 id="hb-feedback-heading" className="text-[15px] font-semibold text-fg">
            Send feedback
          </h2>
          <button type="button" onClick={onClose} className={cn(BUTTON, 'border-line')}>
            Close
          </button>
        </div>

        <fieldset className="flex flex-col gap-1">
          <legend className="sr-only">What is this about?</legend>
          {KINDS.map((k) => (
            <label key={k.id} className="flex cursor-pointer items-center gap-2">
              <input
                type="radio"
                name="hb-feedback-kind"
                checked={kind === k.id}
                onChange={() => {
                  setKind(k.id)
                  setDone(null)
                }}
                className="accent-accent"
              />
              {k.label}
            </label>
          ))}
        </fieldset>

        <label className="flex flex-col gap-1">
          <span className="font-medium text-fg">{KINDS.find((k) => k.id === kind)!.question}</span>
          <textarea
            rows={4}
            value={words}
            onChange={(e) => {
              setWords(e.target.value)
              setDone(null)
            }}
            className="w-full resize-y rounded-md border border-line bg-elevated px-2.5 py-2 text-[13px] text-fg focus:border-accent/60 focus:outline-none"
          />
        </label>

        <section aria-label="What will be sent" className="flex flex-col gap-1">
          <h3 className="font-medium text-fg">This is everything that will be sent</h3>
          {empty ? (
            <p className="text-fg-3">Write something above and you will see it here first.</p>
          ) : (
            <div className="max-h-[22vh] shrink-0 overflow-y-auto rounded-md border border-line bg-tint/[0.04] p-2.5 select-text">
              <p data-testid="feedback-title" className="font-semibold break-words text-fg">
                {report.title}
              </p>
              <pre data-testid="feedback-body" className="mt-2 font-sans break-words whitespace-pre-wrap">
                {report.body}
              </pre>
            </div>
          )}
        </section>

        <p>
          <strong className="text-fg">This report is public: anyone on the internet can read it.</strong> Your GitHub username will show next
          to it. Leave out names, addresses, passwords and anything private. You need a free GitHub account. “Open on GitHub” sends this text
          to GitHub to fill in the form at github.com/{repo}; it is not public until you press the button there.
        </p>
        <p className="text-fg-3">No account? Use “Copy the text instead”.</p>

        {tooLong && !empty && (
          <p role="alert" className="text-unranked">
            Your text is too long to open on GitHub. Make it shorter, or use “Copy the text instead” to keep all of it.
          </p>
        )}

        <div className="flex flex-wrap gap-2">
          <button type="button" disabled={empty || tooLong} onClick={openOnGitHub} className={cn(BUTTON, 'border-accent bg-accent text-on-accent')}>
            Open on GitHub
          </button>
          <button type="button" disabled={empty} onClick={() => void copy()} className={cn(BUTTON, 'border-line-strong text-fg')}>
            Copy the text instead
          </button>
        </div>

        {done && (
          <p role="status" className="text-fg">
            {DONE_TEXT[done]}
          </p>
        )}
      </div>
    </div>
  )
}
