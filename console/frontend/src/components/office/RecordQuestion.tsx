/**
 * "Has your company recorded anything before?", shown while the Office says `record_missing`. The files cannot tell a
 * record that never existed from one that was lost, so only the CEO can answer. A wrong "No" cannot be undone from
 * this page, so "No, start the record" only opens a second step; its "Start the record" asks the backend to start it
 * and reads the Office again. "Yes" sends nothing and says how to put the old file back.
 */
import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { qk, startRecord } from '../../api/queries'

const SECTION = 'max-h-72 overflow-y-auto border-b border-line px-5 py-3 text-[12.5px] leading-relaxed text-fg-2'
const HEADING = 'text-[14px] font-semibold text-fg'
const PRIMARY = 'rounded-md border border-accent/50 bg-accent-soft px-3 py-1.5 font-semibold text-fg enabled:hover:bg-accent/25 disabled:cursor-not-allowed disabled:opacity-45'
const SECONDARY = 'rounded-md border border-line-strong bg-tint/5 px-3 py-1.5 enabled:hover:text-fg disabled:cursor-not-allowed disabled:opacity-45'

// Fixed words for the two reasons whose own text names a command or quotes the script.
const FAILED: Record<string, string> = {
  timeout: 'This is taking too long, so the record may or may not have been started. Wait a moment: if this question stays, try again.',
  script_error: 'The record could not be started. Try again; if it keeps happening, restart the Console.',
}

export function RecordQuestion() {
  const qc = useQueryClient()
  const [step, setStep] = useState<'ask' | 'confirm' | 'restore'>('ask')
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const headingRef = useRef<HTMLHeadingElement>(null)
  const switched = useRef(false)

  // The pressed button disappears when the text changes, so the keyboard focus moves to the new heading.
  useEffect(() => {
    if (switched.current) headingRef.current?.focus()
  }, [step])

  const show = (next: typeof step) => {
    switched.current = true
    setProblem(null)
    setStep(next)
  }

  const start = async () => {
    setBusy(true)
    setProblem(null)
    try {
      const r = await startRecord()
      if (!r.ok) setProblem(FAILED[r.reason ?? ''] ?? `The record was not started. ${r.message}`)
      // A conflict means this page is out of date; after a timeout the record may have been started anyway.
      if (r.ok || r.reason === 'conflict' || r.reason === 'timeout') await qc.invalidateQueries({ queryKey: qk.office })
    } catch {
      // No reading again here: a second failure would replace the whole Office, and this message with it.
      setProblem('Could not reach the Console, so the record may not have been started. Check that the Console is running, then try again.')
    }
    setBusy(false)
    // Back to the question, which shows what went wrong; trying again takes both steps.
    setStep('ask')
  }

  if (step === 'restore') {
    return (
      <section aria-label="Company record" className={SECTION}>
        <h2 ref={headingRef} tabIndex={-1} className={HEADING}>
          Put your old record back
        </h2>
        <p className="mt-1">
          Find your old copy of the file named <strong className="text-fg">ledger.jsonl</strong>, for example in a backup. Copy it into the folder named company, where your company’s files are kept. If a file with that name is already there, it is empty: replace it. If you press Pause on someone, the refusal shows the full location.
        </p>
        <p className="mt-1">
          This page checks again by itself, and this message goes away once the file is back. If you cannot find an old copy, leave things as they are and ask the person who looks after this computer.
        </p>
        <p className="mt-1 text-attention">Until it is back, the Office refuses Accept, Send back, Pause, Resume, Fire and Rename, and nobody can be hired.</p>
        <button type="button" onClick={() => show('ask')} className={`mt-2 ${SECONDARY}`}>
          Back to the question
        </button>
      </section>
    )
  }

  if (step === 'confirm') {
    return (
      <section aria-label="Company record" className={SECTION}>
        <h2 ref={headingRef} tabIndex={-1} className={HEADING}>
          Start a new, empty record?
        </h2>
        <p className="mt-1">Do this only if nothing was ever recorded. This question will not come back. If you are not sure, go back and choose Yes.</p>
        <div className="mt-2 flex flex-wrap gap-2">
          {/* The second click of a double-click on "No, start the record" can land here, so it is ignored. A key press counts 0. */}
          <button type="button" disabled={busy} onClick={(e) => { if (e.detail < 2) void start() }} className={PRIMARY}>
            {busy ? 'Starting…' : 'Start the record'}
          </button>
          <button type="button" disabled={busy} onClick={() => show('ask')} className={SECONDARY}>
            Go back
          </button>
        </div>
      </section>
    )
  }

  return (
    <section aria-label="Company record" className={SECTION}>
      <h2 ref={headingRef} tabIndex={-1} className={HEADING}>
        Has your company recorded anything before?
      </h2>
      <p className="mt-1">
        The record is where the Office writes down your decisions about finished work and your staff. It is missing or empty. Until this is sorted out, the Office cannot save those decisions.
      </p>
      <div className="mt-2 flex flex-wrap gap-2">
        <button type="button" onClick={() => show('confirm')} className={PRIMARY}>
          No, start the record
        </button>
        <button type="button" onClick={() => show('restore')} className={SECONDARY}>
          Yes
        </button>
      </div>
      {problem && (
        <p role="alert" className="mt-2 text-attention">
          {problem}
        </p>
      )}
    </section>
  )
}
