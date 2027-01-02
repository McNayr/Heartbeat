/**
 * Master Control's questions, answered here: the words, option buttons, free text and what happens while it waits.
 * An answer is a note in the vault and approves nothing. A draft keeps the version it was started on, so a note
 * changed meanwhile comes back as a conflict that shows both.
 */
import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { MASTER_CONTROL } from '../../lib/names'
import { NoAnswerLine } from '../ui/NoAnswer'
import { obsidianUrl } from '../vault/live/api'
import { AnswerRefused, questionsKey, saveAnswer, useQuestions, type Question, type Slot } from './api'

const BUTTON = 'cursor-pointer rounded-md border px-3 py-1 text-[12.5px] text-fg hover:bg-tint/[0.06] disabled:cursor-default disabled:opacity-50'

function ObsidianLink({ vault, path }: { vault: string | null; path: string | null }) {
  if (!vault || !path) return null
  return (
    <a href={obsidianUrl(vault, path)} className="text-[12px] text-accent-strong underline underline-offset-2">
      Open in Obsidian
    </a>
  )
}

interface Draft {
  picked: string | null
  words: string
  /** what the note held when the draft was started */
  seen: { version: string; answer: string; stamp: string }
}

interface Conflict {
  message: string
  current: string
  version: string
  seen: string | undefined
}

/** What was typed and is not saved. The panel holds it, so it outlasts a card that a failed refresh takes away. */
interface Kept {
  draft: Draft | null
  changing: boolean
  conflict: Conflict | null
}

const NOTHING: Kept = { draft: null, changing: false, conflict: null }

interface CardProps {
  question: Question
  vault: string | null
  kept: Record<string, Kept>
  keep: (key: string, change: (kept: Kept) => Kept) => void
}

function SlotCard({ question, slot, vault, kept, keep }: CardProps & { slot: Slot }) {
  const client = useQueryClient()
  const key = `${question.id}\n${slot.slot}`
  const { draft, changing, conflict } = kept[key] ?? NOTHING
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<{ text: string; failed: boolean } | null>(null)
  const name = slot.heading ? `${question.title}: ${slot.heading}` : question.title
  const text = draft ? (draft.picked ?? draft.words).trim() : ''
  const now = { version: question.version, answer: slot.answer, stamp: slot.stamp }
  const seen = draft?.seen ?? now

  const edit = (change: Partial<Draft>) => {
    setResult(null)
    keep(key, (k) => ({ ...k, draft: { picked: null, words: '', ...k.draft, ...change, seen: k.draft?.seen ?? now } }))
  }
  const clear = () => keep(key, () => NOTHING)

  const save = async (version: string, replace: boolean, stamp: string | undefined) => {
    setBusy(true)
    setResult(null)
    try {
      const { marked } = await saveAnswer(question.id, { slot: slot.slot, text, version, replace, ...(slot.slot ? { seen: stamp } : {}) })
      clear()
      setResult({
        text: `Saved in the note. It approves no gated action.${marked ? '' : ' The note could not be marked as answered from the Console.'}`,
        failed: false,
      })
    } catch (error) {
      if (error instanceof AnswerRefused && error.current !== undefined && error.version) {
        const found = { message: error.message, current: error.current, version: error.version, seen: error.seen }
        keep(key, (k) => ({ ...k, conflict: found }))
      } else {
        setResult({ text: error instanceof Error ? error.message : 'The answer could not be confirmed.', failed: true })
      }
    } finally {
      await Promise.all([client.invalidateQueries({ queryKey: questionsKey }), client.invalidateQueries({ queryKey: ['today'] })])
      setBusy(false)
    }
  }

  // a draft stays in sight if the note has since lost its answer line
  const form = question.writable && (draft !== null || (!slot.fault && (!slot.answer || changing)))
  return (
    <li aria-label={name} className="rounded-md border border-line bg-panel p-2.5">
      <h3 className="text-[13.5px] font-semibold break-words text-fg">{name}</h3>
      {question.due && <p className="text-[12px] text-fg-3">Due {question.due}</p>}
      {slot.text && <p className="mt-1 text-[13px] break-words whitespace-pre-wrap text-fg-2">{slot.text}</p>}
      {slot.options.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-2">
          {slot.options.map((option) => (
            <button
              key={option.value}
              type="button"
              disabled={!form || busy || !!slot.fault}
              aria-pressed={draft?.picked === option.value}
              onClick={() => edit({ picked: option.value, words: '' })}
              className={`${BUTTON} ${draft?.picked === option.value ? 'border-accent bg-accent/15' : 'border-line'}`}
            >
              {option.value}. {option.label}
            </button>
          ))}
        </div>
      )}
      {slot.suggest && <p className="mt-2 text-[12px] text-fg-3">{MASTER_CONTROL} suggests: {slot.suggest}</p>}
      <p className="mt-1 text-[12px] text-fg-3">If you wait: {slot.until ?? 'n/a (the note does not say)'}</p>
      {slot.answer && (
        <p className="mt-2 text-[13px] break-words whitespace-pre-wrap text-fg">
          <span className="text-fg-3">Answer in the note: </span>
          {slot.answer}
        </p>
      )}
      {slot.fault && question.writable && <p className="mt-2 text-[12.5px] text-unranked">{slot.fault}</p>}
      {form && (
        <div className="mt-2 flex flex-col items-start gap-2">
          <textarea
            aria-label={`Your answer to ${name}`}
            rows={2}
            value={draft?.words ?? ''}
            disabled={busy}
            placeholder={slot.options.length ? 'Or type your own words' : 'Type your answer'}
            onChange={(e) => edit({ words: e.target.value, picked: null })}
            className="w-full rounded-md border border-line bg-panel px-2 py-1 text-[13px] text-fg"
          />
          {!conflict && (
            <button type="button" disabled={busy || !text || !!slot.fault} onClick={() => void save(seen.version, seen.answer !== '', seen.stamp)} className={`${BUTTON} border-accent/60`}>
              {seen.answer ? 'Replace the answer' : 'Save answer'}
            </button>
          )}
        </div>
      )}
      {conflict && (
        <div role="alert" className="mt-2 rounded-md border border-unranked/60 px-2.5 py-2 text-[12.5px] text-fg-2">
          <p className="text-unranked">{conflict.message}</p>
          <p className="mt-1 break-words whitespace-pre-wrap">In the note now: {conflict.current || 'no answer yet'}</p>
          <p className="break-words whitespace-pre-wrap">Yours: {text}</p>
          <div className="mt-2 flex flex-wrap gap-2">
            <button type="button" disabled={busy || !text || !!slot.fault} onClick={() => void save(conflict.version, conflict.current !== '', conflict.seen)} className={`${BUTTON} border-accent/60`}>
              Save mine
            </button>
            <button type="button" disabled={busy} onClick={clear} className={`${BUTTON} border-line`}>
              Keep what is in the note
            </button>
          </div>
        </div>
      )}
      {result && (
        <p role={result.failed ? 'alert' : 'status'} className={`mt-2 text-[12.5px] ${result.failed ? 'text-unranked' : 'text-fg-2'}`}>
          {result.text}
        </p>
      )}
      <div className="mt-2 flex flex-wrap items-center gap-3">
        {question.writable && slot.answer && !slot.fault && !form && (
          <button type="button" onClick={() => keep(key, (k) => ({ ...k, changing: true }))} className={`${BUTTON} border-line`}>
            Change the answer
          </button>
        )}
        <ObsidianLink vault={vault} path={question.path} />
      </div>
    </li>
  )
}

/** A note nothing can be saved to says why, unless the reason is the switch, which the panel says once. */
function QuestionCards({ question, vault, kept, keep }: CardProps) {
  const why = !question.writable && question.reason !== 'off' ? question.message : null
  if (!question.slots.length) {
    return (
      <li aria-label={question.title} className="rounded-md border border-line bg-panel p-2.5">
        <h3 className="text-[13.5px] font-semibold break-words text-fg">{question.title}</h3>
        <p className="text-[12.5px] text-unranked">{why ?? 'This note could not be shown here.'}</p>
        <ObsidianLink vault={vault} path={question.path} />
      </li>
    )
  }
  return (
    <>
      {why && <li className="text-[12.5px] text-unranked">{why}</li>}
      {question.intro && (
        <li aria-label={`${question.title}: introduction`} className="rounded-md border border-line bg-panel p-2.5">
          <h3 className="text-[13.5px] font-semibold break-words text-fg">{question.title}</h3>
          <p className="mt-1 text-[13px] break-words whitespace-pre-wrap text-fg-2">{question.intro}</p>
        </li>
      )}
      {question.slots.map((slot) => (
        <SlotCard key={slot.slot} question={question} slot={slot} vault={vault} kept={kept} keep={keep} />
      ))}
    </>
  )
}

export function QuestionsPanel({ focus, onClose }: { focus: string | null; onClose: () => void }) {
  const query = useQuestions()
  const data = query.data
  const [kept, setKept] = useState<Record<string, Kept>>({})
  const keep: CardProps['keep'] = (key, change) => setKept((all) => ({ ...all, [key]: change(all[key] ?? NOTHING) }))
  // the one that was opened comes first
  const questions = data ? [...data.questions].sort((a, b) => Number(b.id === focus) - Number(a.id === focus)) : []
  return (
    <section aria-label={`Questions from ${MASTER_CONTROL}`} className="flex flex-col gap-2 rounded-panel border border-line p-3">
      <div className="flex items-center gap-2">
        <h2 className="text-[15px] font-semibold text-fg">Questions from {MASTER_CONTROL}</h2>
        <button type="button" onClick={onClose} className={`${BUTTON} ml-auto border-line`}>
          Close
        </button>
      </div>
      <p className="text-[12.5px] text-fg-3">
        Your answer is saved in the question&apos;s note in your vault. An answer never approves a gated action. The Console cannot prove who clicked.
      </p>
      {!data && !query.isError && <p className="text-[12.5px] text-fg-3">Reading your questions…</p>}
      {!data && query.isError && <p role="alert" className="text-[12.5px] text-unranked">Your questions could not be read.</p>}
      {!data && query.isError && <NoAnswerLine error={query.error} />}
      {data && query.isError && <p className="text-[12.5px] text-unranked">Not refreshed: this is the last list that was read.</p>}
      {data && !data.available && <p role="alert" className="text-[12.5px] text-unranked">Your questions were not read. {data.reason}</p>}
      {data && !data.available && Object.values(kept).some((k) => k.draft) && (
        <p className="text-[12.5px] text-fg-2">What you typed is kept while this panel stays open.</p>
      )}
      {data && !data.set_up && <p className="text-[12.5px] text-fg-2">No vault is set up, so there are no questions to read.</p>}
      {data?.write_message && <p className="text-[12.5px] text-unranked">{data.write_message}</p>}
      {data?.partial && <p className="text-[12.5px] text-unranked">{data.partial}</p>}
      {data?.available && data.set_up && !data.partial && !questions.length && <p className="text-[12.5px] text-fg-2">No questions are open.</p>}
      {data?.available && focus && !questions.some((q) => q.id === focus) && (
        <p className="text-[12.5px] text-fg-2">The question you opened is not in this list. It may be closed already.</p>
      )}
      <ul className="flex flex-col gap-2">
        {questions.map((q) => (
          <QuestionCards key={q.id} question={q} vault={data?.vault ?? null} kept={kept} keep={keep} />
        ))}
      </ul>
    </section>
  )
}
