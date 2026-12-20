import type { Project } from '../api/types'

/** Case-insensitive search across the fields the operator thinks in. */
export function matchesSearch(p: Project, q: string): boolean {
  const s = q.trim().toLowerCase()
  if (!s) return true
  return [p.name, p.slug, p.mission, p.state_summary, p.status].some((v) => v.toLowerCase().includes(s))
}
