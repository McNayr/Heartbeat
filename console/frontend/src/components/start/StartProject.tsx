/**
 * "Start a project" in plain words: three questions become a message to Master Control that he can edit. Nothing leaves
 * this panel until he presses Send; until then the words stay in the draft.
 */
import { useState } from 'react'
import { Send } from 'lucide-react'
import { MASTER_CONTROL } from '../../lib/names'
import { compose, EMPTY_DRAFT, saveDraft, useDraft, type Draft } from './draft'

const QUESTIONS = [
  { key: 'what', label: 'What do you want to make?', hint: 'For example: a page that shows which invoices are late.' },
  { key: 'whom', label: 'Who is it for?', hint: 'For example: me, my bookkeeper, our customers.' },
  { key: 'done', label: 'How will you know it is done?', hint: 'For example: I can see every late invoice in one list.' },
] as const

const FIELD = 'w-full rounded-card border border-line bg-tint/[0.03] px-2.5 py-2 text-[13px] text-fg placeholder:text-fg-4 focus:border-accent/60 focus:outline-none'
const PRIMARY = 'flex h-8 items-center gap-1.5 rounded-md bg-accent px-3 text-[12.5px] font-medium text-on-accent hover:bg-accent-strong disabled:bg-tint/10 disabled:text-fg-4'
const PLAIN = 'text-[12px] text-fg-3 underline underline-offset-2 hover:text-fg'

export function StartProject({ unconfigured, onSend }: { unconfigured: boolean; onSend: (text: string) => void }) {
  const draft = useDraft()
  const [open, setOpen] = useState(false)
  const set = (change: Partial<Draft>) => saveDraft({ ...draft, ...change })

  const started = draft.message !== null || [draft.what, draft.whom, draft.done].some((a) => a.trim() !== '')
  const edited = draft.message !== null && draft.message !== draft.built
  const write = () => {
    const text = compose(draft)
    set({ message: text, built: text, step: 'message' })
  }
  const send = () => {
    const text = draft.message?.trim()
    if (!text || unconfigured) return
    onSend(text)
    saveDraft(EMPTY_DRAFT)
    setOpen(false)
  }

  return (
    <div className="mt-2">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="rounded-md border border-line px-2.5 py-1 text-[12px] text-fg-2 hover:border-accent/50 hover:text-fg"
      >
        {open ? 'Close (your words are kept)' : started ? 'Continue your new project' : 'Start a project'}
      </button>
      {open && (
        <section aria-label="Start a project" className="glass mt-2 flex flex-col gap-3 rounded-card p-3">
          {unconfigured && (
            <p role="alert" className="text-[12px] text-unranked">
              {MASTER_CONTROL} is not set up on this computer, so this cannot be sent yet. You can still write it; your words are kept in this browser.
            </p>
          )}
          {draft.step === 'questions' || draft.message === null ? (
            <>
              {QUESTIONS.map((q) => (
                <label key={q.key} className="flex flex-col gap-1 text-[12.5px] text-fg-2">
                  {q.label}
                  <textarea rows={2} value={draft[q.key]} placeholder={q.hint} onChange={(e) => set({ [q.key]: e.target.value })} className={FIELD} />
                </label>
              ))}
              <div className="flex flex-wrap items-center gap-3">
                {edited ? (
                  <>
                    <button type="button" onClick={() => set({ step: 'message' })} className={PRIMARY}>
                      Back to your message
                    </button>
                    <button type="button" onClick={write} disabled={!draft.what.trim()} className={PLAIN}>
                      Write it again from these answers (replaces your edits)
                    </button>
                  </>
                ) : (
                  <button type="button" onClick={write} disabled={!draft.what.trim()} className={PRIMARY}>
                    Write the message
                  </button>
                )}
                <p className="text-[11px] text-fg-3">Nothing is sent yet. You read the message first.</p>
              </div>
            </>
          ) : (
            <>
              <label className="flex flex-col gap-1 text-[12.5px] text-fg-2">
                Your message to {MASTER_CONTROL}. Change anything you like.
                <textarea rows={14} value={draft.message} onChange={(e) => set({ message: e.target.value })} className={FIELD} />
              </label>
              <div className="flex items-center gap-3">
                <button type="button" onClick={() => set({ step: 'questions' })} className={PLAIN}>
                  Back to the questions
                </button>
                <button type="button" onClick={send} disabled={unconfigured || !draft.message.trim()} className={`ml-auto ${PRIMARY}`}>
                  <Send className="size-3.5" aria-hidden />
                  Send to {MASTER_CONTROL}
                </button>
              </div>
            </>
          )}
        </section>
      )}
    </div>
  )
}
