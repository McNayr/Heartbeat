/** Which background effect each theme has (its `effect` in theme.ts). A theme without one stays still. */
import { THEMES, type ThemeId } from '../theme'
import { cockpit } from './effects/cockpit'
import { coderain } from './effects/coderain'
import { glyphfall } from './effects/glyphfall'
import { gridtrail } from './effects/gridtrail'
import { hardlight } from './effects/hardlight'
import { lattice } from './effects/lattice'
import { starfield } from './effects/starfield'
import type { Effect, EffectId } from './types'

const EFFECTS: Record<EffectId, () => Effect> = { gridtrail, coderain, lattice, hardlight, cockpit, glyphfall, starfield }

export function effectFor(theme: ThemeId): (() => Effect) | null {
  const id = THEMES.find((t) => t.id === theme)?.effect
  return id ? EFFECTS[id] : null
}
