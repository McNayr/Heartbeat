/** The small panels under the theme dropdown: import or generate a theme, share one, or remove one. */
import { useState, type FormEvent, type ReactNode } from 'react'
import { deleteTheme, generateTheme, importTheme, listThemes, problemWith, themeError } from './api'
import { download, shareText, type ThemeFile } from './themeFile'
import { FILE_THEMES } from './theme'

const FIELD = 'rounded-md border border-line bg-elevated px-2 py-1 text-[12px] text-fg focus:border-accent/60'
const BUTTON = 'rounded-md border border-line-strong px-2 py-1 text-[12px] text-fg-2 hover:bg-hover disabled:opacity-50'
const DANGER = 'rounded-md border border-attention/50 px-2 py-1 text-[12px] text-fg hover:bg-attention/15 disabled:opacity-50'
// Solid: inside the top bar's blur, its own blur does not reach the page. A low window scrolls it.
// Each panel takes tabIndex -1, so a click on its text keeps the focus (and so Escape) inside it.
const PANEL =
  'glass-strong bg-[color:rgb(from_var(--color-panel)_r_g_b/1)]! absolute top-full right-0 z-50 mt-1 flex max-h-[calc(100vh-56px)] w-[300px] flex-col gap-2 overflow-y-auto rounded-lg p-3 text-[12px] text-fg-2'
const MAX_BYTES = 16 * 1024

function Problem({ children }: { children: ReactNode }) {
  return (
    <p role="alert" className="text-attention">
      {children}
    </p>
  )
}

interface Props {
  action: 'import' | 'generate'
  onSaved: (theme: ThemeFile) => void
  onClose: () => void
}

export function ThemePanel({ action, onSaved, onClose }: Props) {
  const seeds = FILE_THEMES[0]!.seeds!
  const [text, setText] = useState('')
  const [name, setName] = useState('')
  const [ground, setGround] = useState(seeds.ground)
  const [accent, setAccent] = useState(seeds.accent)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const save = async (make: () => Promise<ThemeFile>) => {
    setBusy(true)
    setError(null)
    try {
      onSaved(await make())
    } catch (e) {
      setError(themeError(e))
      setBusy(false)
    }
  }

  const readFile = async (file: File | undefined) => {
    if (!file) return
    if (file.size > MAX_BYTES) return setError('That file is larger than 16 KB, so it is not a theme file.')
    await save(() => file.text().then(importTheme))
  }

  const submit = (event: FormEvent) => {
    event.preventDefault()
    void save(() => (action === 'import' ? importTheme(text) : generateTheme({ name, ground, accent })))
  }

  const title = action === 'import' ? 'Import a theme' : 'Generate a theme'
  return (
    <form role="dialog" tabIndex={-1} aria-label={title} onSubmit={submit} onKeyDown={(e) => e.key === 'Escape' && onClose()} className={PANEL}>
      <span className="font-semibold text-fg">{title}</span>
      {action === 'import' ? (
        <>
          <p>Themes from a file are not checked by us. A theme can only change colours. Green, amber and red stay the same; other status colours can change.</p>
          <label className="flex flex-col gap-1">
            Theme file
            <input type="file" accept=".json,application/json" disabled={busy} onChange={(e) => void readFile(e.target.files?.[0])} />
          </label>
          <label className="flex flex-col gap-1">
            Or paste it
            <textarea rows={4} value={text} onChange={(e) => setText(e.target.value)} className={`${FIELD} font-mono`} />
          </label>
        </>
      ) : (
        <>
          <label className="flex flex-col gap-1">
            Name
            <input autoFocus required maxLength={60} value={name} onChange={(e) => setName(e.target.value)} className={FIELD} />
          </label>
          <label className="flex items-center justify-between">
            Ground colour
            <input type="color" value={ground} onChange={(e) => setGround(e.target.value)} />
          </label>
          <label className="flex items-center justify-between">
            Accent colour
            <input type="color" value={accent} onChange={(e) => setAccent(e.target.value)} />
          </label>
        </>
      )}
      {error && <Problem>{error}</Problem>}
      <div className="flex justify-end gap-2">
        <button type="button" className={BUTTON} onClick={onClose}>
          Cancel
        </button>
        <button type="submit" className={BUTTON} disabled={busy || (action === 'import' ? !text.trim() : !name.trim())}>
          {action === 'import' ? 'Import' : 'Generate and save'}
        </button>
      </div>
    </form>
  )
}

/** `label` is the theme's name as the menu shows it: with its id when another theme has the same name. */
export function SharePanel({ theme, label, onClose }: { theme: ThemeFile; label: string; onClose: () => void }) {
  const [copied, setCopied] = useState(false)
  const [refused, setRefused] = useState(false)

  const copy = async () => {
    setCopied(false)
    setRefused(false)
    try {
      // Also throws where the browser offers no clipboard at all.
      await navigator.clipboard.writeText(shareText(theme))
      setCopied(true)
    } catch {
      setRefused(true)
    }
  }

  return (
    <div role="dialog" tabIndex={-1} aria-label="Share this theme" onKeyDown={(e) => e.key === 'Escape' && onClose()} className={PANEL}>
      <span className="font-semibold break-words text-fg">Share "{label}"</span>
      <p className="break-words">Send the file or the text to someone. They open the theme menu, choose Import, and add it. It holds the theme's name, its id ({theme.id}) and its colours, nothing else.</p>
      {copied && <p role="status">Copied.</p>}
      {refused && <Problem>The browser would not copy the text. Use Download file instead.</Problem>}
      <div className="flex flex-wrap justify-end gap-2">
        <button type="button" autoFocus className={BUTTON} onClick={onClose}>
          Close
        </button>
        <button type="button" className={BUTTON} onClick={() => download(theme)}>
          Download file
        </button>
        <button type="button" className={BUTTON} onClick={() => void copy()}>
          Copy as text
        </button>
      </div>
    </div>
  )
}

interface RemoveProps {
  theme: ThemeFile
  label: string
  /** Called only once the server has deleted the theme, or answered that it has none. */
  onRemoved: () => void
  onClose: () => void
}

export function RemovePanel({ theme, label, onRemoved, onClose }: RemoveProps) {
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const remove = async () => {
    setBusy(true)
    setError(null)
    try {
      // The id may hold another theme by now: this page's list is only as new as its load.
      const { themes, problems } = await listThemes()
      const now = themes.find((t) => t.id === theme.id)
      if (now && shareText(now) !== shareText(theme)) throw new Error('This theme has changed since the page loaded, so nothing was removed. Reload the page to see it.')
      // A skipped file cannot be compared with the theme shown here.
      const problem = problemWith(theme.id, problems)
      if (problem) throw new Error(`The saved file ${problem.file} could not be checked (${problem.error}), so nothing was removed.`)
      await deleteTheme(theme.id)
    } catch (e) {
      setError(themeError(e))
      setBusy(false)
      return
    }
    onRemoved()
  }

  // Once Remove is sent it cannot be called back, so Cancel and Escape wait for the answer.
  return (
    <div role="dialog" tabIndex={-1} aria-label="Remove this theme" onKeyDown={(e) => e.key === 'Escape' && !busy && onClose()} className={PANEL}>
      <p className="break-words text-fg">Remove "{label}"? This deletes it from this computer and can't be undone.</p>
      {error && <Problem>{error}</Problem>}
      <div className="flex flex-wrap justify-end gap-2">
        <button type="button" className={BUTTON} onClick={() => download(theme)}>
          Download a copy
        </button>
        <button type="button" autoFocus className={BUTTON} disabled={busy} onClick={onClose}>
          Cancel
        </button>
        <button type="button" className={DANGER} disabled={busy} onClick={() => void remove()}>
          Remove
        </button>
      </div>
    </div>
  )
}
