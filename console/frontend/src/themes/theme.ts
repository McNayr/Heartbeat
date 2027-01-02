/**
 * The theme choice: a theme id and Dark / Light / System, kept in localStorage and shown as data-theme /
 * data-mode on <html>. A built-in from themes.css needs nothing else. A theme file (Neon Rain, or one saved
 * through /api/themes) has its colours set on <html> with style.setProperty; the chosen file is also cached in
 * localStorage so it applies before the server answers. index.html repeats the read-and-apply step inline so
 * the first paint already has the right colours; keep the two in step (the theme tests run that script).
 */
import { useSyncExternalStore } from 'react'
import neonRain from './builtin/neon-rain.json'
import { packName } from './names'
import { TOKENS, cssVar, isThemeFile, type ThemeFile } from './themeFile'

/**
 * `canvas` mirrors --color-canvas in themes.css, for the browser's theme-color. `effect` is the reactive
 * background (fx/registry.ts); null stays still.
 */
export const THEMES = [
  { id: 'halo', ...packName('halo'), effect: 'hardlight', canvas: { dark: '#020511', light: '#dfe8fa' } },
  { id: 'classic', name: 'Classic', effect: null, canvas: { dark: '#07080a', light: '#f4f5f7' } },
  { id: 'grid-encom', ...packName('grid-encom'), effect: 'gridtrail', canvas: { dark: '#01060a', light: '#e8f4f8' } },
  { id: 'grid-dillinger', ...packName('grid-dillinger'), effect: 'coderain', canvas: { dark: '#050506', light: '#f1f0f1' } },
  { id: 'grid-ares', ...packName('grid-ares'), effect: 'lattice', canvas: { dark: '#080202', light: '#f8eeea' } },
  { id: 'titan-cockpit', ...packName('titan-cockpit'), effect: 'cockpit', canvas: { dark: '#0b0d0b', light: '#e9ebe4' } },
  { id: 'code-rain', ...packName('code-rain'), effect: 'glyphfall', canvas: { dark: '#010502', light: '#f1f2f2' } },
  { id: 'chrome-pirate', ...packName('chrome-pirate'), effect: 'starfield', canvas: { dark: '#050812', light: '#e6eaef' } },
] as const

export const MODE_CHOICES = [
  { id: 'dark', name: 'Dark' },
  { id: 'light', name: 'Light' },
  { id: 'system', name: 'System' },
] as const

/** Built-ins that are theme files. They have no background effect. */
export const FILE_THEMES: readonly ThemeFile[] = [neonRain as ThemeFile]

/** A themes.css built-in, or the id of a theme file. */
export type ThemeId = (typeof THEMES)[number]['id'] | (string & {})
export type ModeChoice = (typeof MODE_CHOICES)[number]['id']
export type Mode = 'dark' | 'light'
export interface ThemeChoice {
  id: ThemeId
  mode: ModeChoice
}

export const STORAGE_KEY = 'heartbeat.theme'
/** The saved theme file in use, so it needs no server to show. */
export const FILE_KEY = 'heartbeat.theme.file'
export const DEFAULT_CHOICE: ThemeChoice = { id: 'halo', mode: 'dark' }

const LIGHT_QUERY = '(prefers-color-scheme: light)'
const listeners = new Set<() => void>()
/** Used only when the browser refuses localStorage. */
let unsaved: ThemeChoice | null = null
let unsavedFile: ThemeFile | null = null

export function cachedFile(): ThemeFile | null {
  if (unsavedFile) return unsavedFile
  try {
    const stored: unknown = JSON.parse(window.localStorage.getItem(FILE_KEY) ?? 'null')
    return isThemeFile(stored) ? stored : null
  } catch {
    return null
  }
}

/** The theme file behind an id; null for a themes.css built-in or an unknown id. */
export function fileTheme(id: string): ThemeFile | null {
  const builtIn = FILE_THEMES.find((t) => t.id === id)
  if (builtIn) return builtIn
  const cached = cachedFile()
  return cached?.id === id ? cached : null
}

export function readChoice(): ThemeChoice {
  if (unsaved) return unsaved
  try {
    const stored = JSON.parse(window.localStorage.getItem(STORAGE_KEY) ?? 'null') as Partial<ThemeChoice> | null
    return {
      id: THEMES.find((t) => t.id === stored?.id)?.id ?? (stored?.id ? fileTheme(stored.id)?.id : undefined) ?? DEFAULT_CHOICE.id,
      mode: MODE_CHOICES.find((m) => m.id === stored?.mode)?.id ?? DEFAULT_CHOICE.mode,
    }
  } catch {
    return DEFAULT_CHOICE
  }
}

export function resolveMode(mode: ModeChoice): Mode {
  if (mode !== 'system') return mode
  return window.matchMedia(LIGHT_QUERY).matches ? 'light' : 'dark'
}

export function applyTheme(choice: ThemeChoice = readChoice()): void {
  const mode = resolveMode(choice.mode)
  const root = document.documentElement
  root.dataset.theme = choice.id
  root.dataset.mode = mode
  root.style.colorScheme = mode
  root.classList.toggle('dark', mode === 'dark')
  const file = fileTheme(choice.id)
  for (const token of TOKENS) {
    if (file) root.style.setProperty(cssVar(token), file[mode][token])
    else root.style.removeProperty(cssVar(token))
  }
  const theme = THEMES.find((t) => t.id === choice.id) ?? THEMES[0]
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', file ? file[mode].canvas : theme.canvas[mode])
  document.querySelector('meta[name="color-scheme"]')?.setAttribute('content', mode)
}

/** Keeps a saved theme's colours for this browser, and re-applies if it is the one in use. */
export function cacheFile(theme: ThemeFile): void {
  try {
    window.localStorage.setItem(FILE_KEY, JSON.stringify(theme))
    unsavedFile = null
  } catch {
    unsavedFile = theme
  }
  applyTheme()
}

/** Chooses a theme file (saved or built-in), caching it so the next first paint has its colours. */
export function chooseFile(theme: ThemeFile): void {
  cacheFile(theme)
  setTheme({ id: theme.id })
}

/** Drops this browser's copy of a removed theme file. If it was in use, Halo returns in the same mode. */
export function forgetFile(id: string): void {
  // Asked first: without its cached file, readChoice() already answers Halo.
  const inUse = readChoice().id === id
  if (unsavedFile?.id === id) unsavedFile = null
  try {
    const stored = JSON.parse(window.localStorage.getItem(FILE_KEY) ?? 'null') as { id?: unknown } | null
    if (stored?.id === id) window.localStorage.removeItem(FILE_KEY)
  } catch {
    // No storage, or nothing readable in it: there is no copy to drop.
  }
  if (inUse) setTheme({ id: DEFAULT_CHOICE.id })
}

export function setTheme(patch: Partial<ThemeChoice>): void {
  const next = { ...readChoice(), ...patch }
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next))
    unsaved = null
  } catch {
    unsaved = next
  }
  applyTheme(next)
  listeners.forEach((l) => l())
}

/** Re-applies when the OS switches (System) and when another tab changes the choice. */
function subscribe(listener: () => void): () => void {
  const changed = () => {
    applyTheme()
    listener()
  }
  const media = window.matchMedia(LIGHT_QUERY)
  listeners.add(listener)
  media.addEventListener('change', changed)
  window.addEventListener('storage', changed)
  return () => {
    listeners.delete(listener)
    media.removeEventListener('change', changed)
    window.removeEventListener('storage', changed)
  }
}

function snapshot(): string {
  const { id, mode } = readChoice()
  return `${id} ${mode} ${resolveMode(mode)}`
}

export function useTheme(): ThemeChoice & { resolved: Mode } {
  const [id, mode, resolved] = useSyncExternalStore(subscribe, snapshot).split(' ') as [ThemeId, ModeChoice, Mode]
  return { id, mode, resolved }
}
