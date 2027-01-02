/**
 * The display names (and tooltips) of the built-in themes, in one place. A build may override them with
 * VITE_THEME_NAMES, set in the untracked frontend/.env.local: one line of JSON, keyed by theme id, e.g.
 * VITE_THEME_NAMES={"halo":{"name":"Honeycomb","tooltip":"Our own words"}}
 * Anything it leaves out keeps the name below. The theme ids never change.
 */
const NAMES = {
  halo: { name: 'Hex Shield', tooltip: 'A faint hexagonal field that flares where the pointer passes' },
  'grid-encom': { name: 'Grid · Cyan', tooltip: 'Cyan grid lines that light up behind the pointer' },
  'grid-dillinger': { name: 'Grid · Crimson', tooltip: 'Falling code over scanlines, in crimson' },
  'grid-ares': { name: 'Grid · Ember', tooltip: 'A red-orange lattice that bends toward the pointer' },
  'titan-cockpit': { name: 'Titan Cockpit', tooltip: "A pilot's helmet inside a walker's cockpit" },
  'code-rain': { name: 'Code Rain', tooltip: 'Falling glyphs; they quicken while agents work' },
  'chrome-pirate': { name: 'Chrome Pirate', tooltip: 'A borrowed starship. The shiny AI in charge would like you to admire it.' },
} as const

export type PackId = keyof typeof NAMES

type Label = { name: string; tooltip: string }

export function packName(id: PackId, override: string | undefined = import.meta.env.VITE_THEME_NAMES): Label {
  if (!override) return NAMES[id]
  try {
    const own = (JSON.parse(override) as Partial<Record<PackId, Partial<Label>>> | null)?.[id]
    return { name: own?.name || NAMES[id].name, tooltip: own?.tooltip || NAMES[id].tooltip }
  } catch {
    console.warn('VITE_THEME_NAMES is not valid JSON; using the built-in theme names.')
    return NAMES[id]
  }
}
