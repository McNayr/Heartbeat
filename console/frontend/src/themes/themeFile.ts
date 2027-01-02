/**
 * The theme file (`heartbeat-theme` v1). The backend (theme_format.py) is the strict validator; this side checks
 * again before a value reaches the page: only known tokens, only hex colours, set with style.setProperty.
 */

/** In file order; the same list as TOKENS in backend/heartbeat_console/theme_format.py. */
export const TOKENS = [
  'canvas', 'panel', 'elevated', 'hover', 'line', 'line-strong', 'fg', 'fg-2', 'fg-3', 'fg-4',
  'accent', 'accent-strong', 'accent-soft', 'active', 'unranked', 'paused', 'attention', 'attention-soft',
  'running', 'review', 'done', 'ready', 'idle', 'unknown', 'tool', 'tint', 'well', 'scrim', 'on-accent',
  'on-attention', 'glow', 'glass-bg', 'glass-edge', 'shadow-color',
] as const

export type Token = (typeof TOKENS)[number]
export type Tokens = Record<Token, string>

export interface ThemeFile {
  format: 'heartbeat-theme'
  version: 1
  id: string
  name: string
  seeds?: { ground: string; accent: string }
  dark: Tokens
  light: Tokens
}

const HEX = /^#(?:[0-9a-f]{6}|[0-9a-f]{8})$/i
const ID = /^[a-z0-9]+(?:-[a-z0-9]+)*$/

/** The custom property a token sets. */
export function cssVar(token: Token): string {
  return token === 'glass-bg' || token === 'glass-edge' || token === 'shadow-color' ? `--${token}` : `--color-${token}`
}

/**
 * The text to pass on, built from the known keys only: a cached or listed object may carry more.
 * For a saved theme it is what GET /api/themes/{id}/export serves.
 */
export function shareText(theme: ThemeFile): string {
  const colours = (mode: Tokens) => Object.fromEntries(TOKENS.map((token) => [token, mode[token]]))
  const { ground, accent } = theme.seeds ?? {}
  const seeds = ground && accent && HEX.test(ground) && HEX.test(accent) ? { seeds: { ground, accent } } : {}
  const { format, version, id, name } = theme
  return `${JSON.stringify({ format, version, id, name, ...seeds, dark: colours(theme.dark), light: colours(theme.light) }, null, 2)}\n`
}

/** Hands the browser the theme as a file. */
export function download(theme: ThemeFile): void {
  const url = URL.createObjectURL(new Blob([shareText(theme)], { type: 'application/json' }))
  const link = document.createElement('a')
  link.href = url
  link.download = `${theme.id}.heartbeat-theme.json`
  link.click()
  URL.revokeObjectURL(url)
}

export function isThemeFile(value: unknown): value is ThemeFile {
  const t = value as Partial<ThemeFile> | null
  if (!t || t.format !== 'heartbeat-theme' || t.version !== 1) return false
  if (typeof t.id !== 'string' || !ID.test(t.id) || typeof t.name !== 'string') return false
  return [t.dark, t.light].every((mode) => !!mode && TOKENS.every((token) => typeof mode[token] === 'string' && HEX.test(mode[token])))
}
