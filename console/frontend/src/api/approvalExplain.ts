/** The plain-words explanation the backend sends with an approval. It describes the *kind* of command,
 * not what this exact command does. */
export type ApprovalLevel = 'routine' | 'careful' | 'dangerous'

export interface ApprovalExplain {
  level: ApprovalLevel
  /** One sentence: what this kind of command does. */
  what: string
  /** One sentence: the worst that can happen. */
  worst: string
  /** One sentence: what Always allow would permit from then on, for which agent. */
  always: string
  always_ok: boolean
}

const LEVELS: readonly string[] = ['routine', 'careful', 'dangerous']
const text = (v: unknown): string => (typeof v === 'string' ? v.trim() : '')

/** Anything incomplete is null ("we can't explain this one"), never a reassuring guess. */
export function parseExplain(raw: unknown): ApprovalExplain | null {
  if (!raw || typeof raw !== 'object') return null
  const p = raw as Record<string, unknown>
  const level = text(p.level)
  const what = text(p.what)
  const worst = text(p.worst)
  if (!LEVELS.includes(level) || !what || !worst) return null
  const always = text(p.always)
  return { level: level as ApprovalLevel, what, worst, always, always_ok: p.always_ok === true && always !== '' }
}
