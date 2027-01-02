import { useEffect, useRef, useState } from 'react'
import { ThemePanelLayer } from './ThemePanelLayer'
import { isNoAnswer, rawText } from '../lib/noAnswer'
import { listThemes, problemWith, serverAnswered, themeError, type ThemeListing } from './api'
import { RemovePanel, SharePanel, ThemePanel } from './ThemePanel'
import type { ThemeFile } from './themeFile'
import { FILE_THEMES, MODE_CHOICES, THEMES, cacheFile, chooseFile, fileTheme, forgetFile, readChoice, setTheme, useTheme, type ModeChoice } from './theme'

const SELECT = 'h-[30px] rounded-md border border-line bg-elevated px-1.5 text-[12px] text-fg-2 focus:border-accent/60'
// A select is as wide as its longest entry, and a saved name or a list problem would push the top bar off screen.
const THEME_SELECT = `${SELECT} w-[150px] truncate`

/** The open panel. Share and Remove keep the theme they were opened for. */
type Action = { kind: 'import' | 'generate' } | { kind: 'share' | 'remove'; theme: ThemeFile }

/** Theme (with import, share, remove and generate) and Dark / Light / System, in the status strip. */
export function ThemeDropdown() {
  const { id, mode } = useTheme()
  const [listing, setListing] = useState<ThemeListing | null>(null)
  const [failure, setFailure] = useState<{ answered: boolean; reason: string } | null>(null)
  const [action, setAction] = useState<Action | null>(null)
  const saved = listing?.themes ?? []
  const current = fileTheme(id)
  // Not a built-in, and not before the list says what the server has.
  const removable = listing && current && !FILE_THEMES.some((t) => t.id === id) ? current : null
  const packTip = THEMES.flatMap((t) => (t.id === id && 'tooltip' in t ? [t.tooltip] : []))[0]
  // The theme in use stays listed even when the server does not have it (or has not answered yet).
  const elsewhere = current && !FILE_THEMES.some((t) => t.id === id) && !saved.some((t) => t.id === id) ? current : null
  const themeRef = useRef<HTMLSelectElement>(null)
  // Two of the user's themes, or one and a built-in, may share a name: the id tells them apart.
  const names = [...THEMES, ...FILE_THEMES, ...saved, ...(elsewhere ? [elsewhere] : [])].map((t) => t.name)
  const label = (t: ThemeFile) => (names.indexOf(t.name) !== names.lastIndexOf(t.name) ? `${t.name} (${t.id})` : t.name)
  const inUseName = current ? label(current) : undefined

  useEffect(() => {
    let live = true
    listThemes().then(
      (found) => {
        if (!live) return
        setListing(found)
        // The file on the server may have changed since this browser cached it.
        const chosen = found.themes.find((t) => t.id === readChoice().id)
        if (chosen) cacheFile(chosen)
      },
      // `reason` is only a tooltip; with no answer the visible words already say so, and it keeps the raw text.
      (error: unknown) => live && setFailure({ answered: serverAnswered(error), reason: isNoAnswer(error) ? rawText(error) : themeError(error) }),
    )
    return () => {
      live = false
    }
  }, [])

  const choose = (value: string) => {
    if (value === 'action:import') return setAction({ kind: 'import' })
    if (value === 'action:generate') return setAction({ kind: 'generate' })
    if (value === 'action:share') return current ? setAction({ kind: 'share', theme: current }) : undefined
    if (value === 'action:remove') return removable ? setAction({ kind: 'remove', theme: removable }) : undefined
    // Another theme is now in use: a panel about the previous one closes.
    setAction((open) => (open && 'theme' in open ? null : open))
    const file = [...FILE_THEMES, ...saved].find((t) => t.id === value)
    if (file) chooseFile(file)
    else setTheme({ id: value })
  }

  const onSaved = (theme: ThemeFile) => {
    setAction(null)
    setListing((old) => ({ problems: old?.problems ?? [], themes: [...(old?.themes ?? []), theme] }))
    chooseFile(theme)
  }

  const onRemoved = (theme: ThemeFile) => {
    setAction((open) => (open?.kind === 'remove' && open.theme.id === theme.id ? null : open))
    setListing((old) => old && { ...old, themes: old.themes.filter((t) => t.id !== theme.id) })
    forgetFile(theme.id)
  }

  const close = () => setAction(null)
  const skipped = listing?.problems ?? []
  // A skipped file may be this very theme, so then the server does have it.
  const browserOnly = listing && elsewhere && !problemWith(elsewhere.id, skipped)
  return (
    <div className="relative flex items-center gap-1.5">
      <select ref={themeRef} aria-label="Theme" title={packTip ?? inUseName ?? 'Theme'} className={THEME_SELECT} value={id} onChange={(e) => choose(e.target.value)}>
        {[...THEMES, ...FILE_THEMES].map((t) => (
          <option key={t.id} value={t.id}>
            {t.name}
          </option>
        ))}
        <optgroup label="Your themes">
          {saved.map((t) => (
            <option key={t.id} value={t.id}>
              {label(t)}
            </option>
          ))}
          {elsewhere && <option value={elsewhere.id}>{browserOnly ? `${label(elsewhere)} (this browser only)` : label(elsewhere)}</option>}
          {failure && (
            <option disabled title={failure.reason}>
              {failure.answered ? 'Saved themes: could not be read' : 'Saved themes: the server did not answer'}
            </option>
          )}
          {listing && !failure && !saved.length && !elsewhere && !skipped.length && <option disabled>None saved yet</option>}
          {skipped.length > 0 && (
            <option disabled title={skipped.map((p) => `${p.file}: ${p.error}`).join('\n')}>
              Skipped (could not be used): {skipped.map((p) => p.file).join(', ')}
            </option>
          )}
        </optgroup>
        <optgroup label="Theme files">
          <option value="action:import">Import…</option>
          <option value="action:share" disabled={!current}>
            {current ? 'Share this theme…' : 'Share (theme files only)'}
          </option>
          <option value="action:remove" disabled={!removable}>
            Remove this theme…
          </option>
          <option value="action:generate">Generate…</option>
        </optgroup>
      </select>
      <select aria-label="Mode" title="Dark, light or follow the system" className={SELECT} value={mode} onChange={(e) => setTheme({ mode: e.target.value as ModeChoice })}>
        {MODE_CHOICES.map((m) => (
          <option key={m.id} value={m.id}>
            {m.name}
          </option>
        ))}
      </select>
      {action && (
        <ThemePanelLayer returnTo={themeRef}>
          {(action.kind === 'import' || action.kind === 'generate') && <ThemePanel key={action.kind} action={action.kind} onSaved={onSaved} onClose={close} />}
          {action.kind === 'share' && <SharePanel key={action.theme.id} theme={action.theme} label={label(action.theme)} onClose={close} />}
          {action.kind === 'remove' && <RemovePanel key={action.theme.id} theme={action.theme} label={label(action.theme)} onRemoved={() => onRemoved(action.theme)} onClose={close} />}
        </ThemePanelLayer>
      )}
    </div>
  )
}
