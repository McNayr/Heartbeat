/**
 * Name your business: the form the Office shows while there is no company ("What's your business called?" and
 * "Start my company"), and the company's name in the Office header with its Rename button. Both ask the backend,
 * which runs company.py; nothing here has a command to type.
 */
import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useId, useRef, useState } from 'react'
import { Pencil } from 'lucide-react'
import { qk, renameCompany, startCompany } from '../../api/queries'
import type { CompanyActionResult } from '../../api/types'
import { cn } from '../../lib/cn'
import { rawText, sendWords } from '../../lib/noAnswer'
import { RawDetail } from '../ui/NoAnswer'

const MAX_NAME = 60

/** The name as the company will keep it (spaces squeezed), or '' when it is not 1 to 60 characters. */
function cleanName(raw: string): string {
  const name = raw.split(/\s+/).filter(Boolean).join(' ')
  return name.length <= MAX_NAME ? name : ''
}

type Outcome = { ok: boolean; text: string; raw?: string }
/** A rename's answer, with the names it was about: its note is true only while the Office shows one of them. */
type RenameOutcome = Outcome & { names?: [string, string] }

async function ask(call: () => Promise<CompanyActionResult>): Promise<Outcome> {
  try {
    const r = await call()
    return { ok: r.ok, text: r.message }
  } catch (err) {
    return { ok: false, text: sendWords('the name'), raw: rawText(err) }
  }
}

function OutcomeText({ outcome, className }: { outcome: Outcome; className?: string }) {
  return (
    <>
      <p
        role={outcome.ok ? 'status' : 'alert'}
        data-ok={String(outcome.ok)}
        className={cn('rounded-md border px-3 py-2 text-[12.5px] leading-relaxed', outcome.ok ? 'border-active/30 bg-active/10 text-active' : 'border-attention/40 bg-attention/10 text-attention', className)}
      >
        {outcome.text}
      </p>
      {outcome.raw && <RawDetail text={outcome.raw} />}
    </>
  )
}

/** "What's your business called?": a name box and "Start my company" (company.py init --name, through the backend). */
export function StartCompanyForm() {
  const qc = useQueryClient()
  const [value, setValue] = useState('')
  const [busy, setBusy] = useState(false)
  const [outcome, setOutcome] = useState<Outcome | null>(null)
  const boxId = useId()
  const helpId = useId()
  const name = cleanName(value)
  const submit = async () => {
    if (!name || busy) return
    setBusy(true)
    setOutcome(null)
    const result = await ask(() => startCompany(name))
    setOutcome(result)
    setBusy(false)
    if (result.ok) void qc.invalidateQueries({ queryKey: qk.office })
  }
  return (
    <form
      aria-label="Name your business"
      className="glass mx-auto mt-6 w-full max-w-[460px] space-y-3 rounded-panel p-5"
      onSubmit={(e) => {
        e.preventDefault()
        void submit()
      }}
    >
      <h2 className="text-[16px] font-semibold tracking-[-0.01em] text-fg">
        What’s your business called?
      </h2>
      <p id={helpId} className="text-[12.5px] leading-relaxed text-fg-2">
        It goes on your Office. Your Chief of Staff and the rest of the team start work under this name, and you can rename it any time.
      </p>
      <div>
        <label htmlFor={boxId} className="block text-[12px] font-medium text-fg">
          Business name
        </label>
        <input
          id={boxId}
          type="text"
          autoComplete="organization"
          maxLength={MAX_NAME}
          aria-describedby={helpId}
          value={value}
          onChange={(e) => setValue(e.target.value)}
          placeholder="For example: Acme Repairs"
          className="mt-1 w-full rounded-md border border-line-strong bg-well/30 px-2.5 py-2 text-[13px] text-fg placeholder:text-fg-4 focus:border-accent/60 focus:outline-none"
        />
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="submit"
          disabled={!name || busy}
          className="rounded-md border border-accent/50 bg-accent-soft px-3 py-1.5 text-[12.5px] font-semibold text-fg transition-colors duration-150 enabled:hover:border-accent enabled:hover:bg-accent/25 disabled:cursor-not-allowed disabled:opacity-45"
        >
          {busy ? 'Starting…' : 'Start my company'}
        </button>
      </div>
      {outcome && <OutcomeText outcome={outcome} />}
    </form>
  )
}

/** The company's name in the Office header, with "Rename" (company.py rename --name, through the backend). */
export function CompanyName({ name }: { name: string }) {
  const qc = useQueryClient()
  const [editing, setEditing] = useState(false)
  const [value, setValue] = useState(name)
  const [busy, setBusy] = useState(false)
  const [outcome, setOutcome] = useState<RenameOutcome | null>(null)
  const boxRef = useRef<HTMLInputElement>(null)
  const boxId = useId()
  const next = cleanName(value)
  const canSave = !!next && next !== name && !busy
  // "X is now called Y" goes once the Office shows a third name (renamed again elsewhere): it would be wrong then
  const note = outcome && (!outcome.names || outcome.names.includes(name)) ? outcome : null

  useEffect(() => {
    if (editing) boxRef.current?.select()
  }, [editing])

  const open = () => {
    setValue(name)
    setOutcome(null)
    setEditing(true)
  }
  const close = () => {
    setEditing(false)
    setOutcome(null)
  }
  const save = async () => {
    if (!canSave) return
    setBusy(true)
    setOutcome(null)
    const result = await ask(() => renameCompany(next))
    setOutcome(result.ok ? { ...result, names: [name, next] } : result)
    setBusy(false)
    if (result.ok) {
      setEditing(false)
      void qc.invalidateQueries({ queryKey: qk.office })
    }
  }

  return (
    <div data-testid="office-company" className="flex flex-wrap items-center gap-2">
      {editing ? (
        <form
          className="flex flex-wrap items-center gap-1.5"
          onSubmit={(e) => {
            e.preventDefault()
            void save()
          }}
          onKeyDown={(e) => {
            if (e.key === 'Escape' && !busy) {
              e.stopPropagation()
              close()
            }
          }}
        >
          <label htmlFor={boxId} className="sr-only">
            New name for your business
          </label>
          <input
            id={boxId}
            ref={boxRef}
            type="text"
            maxLength={MAX_NAME}
            value={value}
            onChange={(e) => setValue(e.target.value)}
            className="w-[220px] rounded-md border border-line-strong bg-well/30 px-2 py-0.5 text-[12.5px] text-fg focus:border-accent/60 focus:outline-none"
          />
          <button type="submit" aria-label="Save the new name" disabled={!canSave} className="rounded-md border border-accent/50 bg-accent-soft px-2 py-0.5 text-[12px] font-medium text-fg enabled:hover:bg-accent/25 disabled:cursor-not-allowed disabled:opacity-45">
            {busy ? 'Saving…' : 'Save'}
          </button>
          <button type="button" disabled={busy} onClick={close} className="rounded-md border border-line-strong bg-tint/5 px-2 py-0.5 text-[12px] text-fg-2 enabled:hover:text-fg disabled:opacity-45">
            Cancel
          </button>
        </form>
      ) : (
        <>
          <span className="text-[12.5px] font-medium text-fg-2">{name}</span>
          <button type="button" aria-label={`Rename ${name}`} onClick={open} className="inline-flex items-center gap-1 rounded-md border border-line-strong bg-tint/5 px-1.5 py-0.5 text-[11px] text-fg-3 transition-colors duration-150 hover:border-accent/50 hover:text-fg">
            <Pencil className="size-3" aria-hidden />
            Rename
          </button>
        </>
      )}
      {note && <OutcomeText outcome={note} className="px-2 py-0.5 text-[11.5px]" />}
    </div>
  )
}
