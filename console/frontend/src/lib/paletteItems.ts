/** Turns the data the views already load into palette rows, each with where it leads. */
import type { AgentsResponse, AgentSource, BoardResponse, ChatSession, Office, Portfolio } from '../api/types'
import type { Rankable } from './paletteRank'
import { registryUnread } from './projectUnread'

export type PaletteKind = 'page' | 'project' | 'staff' | 'agent' | 'card' | 'chat' | 'job'

/** `clearSearch`: drop the page filter on the way, so it cannot hide what was picked. */
export type PaletteTarget = { type: 'route'; to: string; clearSearch: boolean } | { type: 'chat'; id: string }

export interface PaletteItem extends Rankable {
  kind: PaletteKind
  target: PaletteTarget
}

export interface PaletteData {
  pages: readonly { to: string; label: string; key?: string }[]
  portfolio?: Portfolio
  office?: Office
  board?: BoardResponse
  agents?: AgentsResponse
  chats?: ChatSession[]
}

/** Pages that are now sections of another one: their old names still find them. */
export const OLD_PAGES: PaletteData['pages'] = [
  { to: '/projects?pane=map', label: 'Map', key: '1' },
  { to: '/projects?pane=lanes', label: 'Lanes', key: '7' },
  { to: '/work?pane=board', label: 'Board' },
  { to: '/team?pane=office', label: 'Office', key: '9' },
  { to: '/team?pane=sessions', label: 'Agents' },
  { to: '/chat/steps', label: 'Activity', key: '8' },
]

/** Pages with no menu entry or number key: the palette is one of their ways in. */
export const UNLISTED_PAGES = [
  { to: '/help', label: 'Help' },
  { to: '/decisions', label: 'Decided without you' },
] as const

const ORCHESTRATOR = 'Master Control'
const short = (text: string) => (text.length > 90 ? `${text.slice(0, 89)}…` : text)
const route = (to: string, clearSearch = true): PaletteTarget => ({ type: 'route', to, clearSearch })
const withQuery = (path: string, params: Record<string, string>) => `${path}?${new URLSearchParams(params).toString()}`

function agentRows(agents: AgentsResponse): PaletteItem[] {
  const row = (source: AgentSource, id: string, name: string, detail: string, keywords: string): PaletteItem => ({
    id: `agent:${source}:${id}`,
    kind: 'agent',
    label: short(name || id),
    detail,
    keywords: `${id} ${keywords}`,
    target: route(withQuery('/team', { pane: 'sessions', tab: source, agent: `${source}:${id}` })),
  })
  const { herdr, hermes, claude_code, codex, antigravity } = agents
  return [
    ...(herdr.available ? herdr.agents : []).map((a) =>
      row('herdr', a.id, a.name, `Herdr · ${a.state} · ${a.where || a.workspace || 'n/a'}`, `${a.kind} ${a.program ?? ''} ${a.cwd}`),
    ),
    ...(hermes.available ? hermes.sessions : []).map((s) => {
      const profile = s.profile === 'orchestrator' ? ORCHESTRATOR : s.profile || 'n/a'
      return row('hermes', s.id, s.title, `Hermes · ${profile} · ${s.active ? 'active' : 'ended'}`, `${s.profile} ${s.source} ${s.cwd ?? ''}`)
    }),
    ...(claude_code.available ? claude_code.sessions : []).map((s) =>
      row('claude_code', s.id, s.first_prompt, `Claude Code · ${s.running ? 'running' : 'stopped'} · ${s.cwd ?? 'n/a'}`, s.first_prompt),
    ),
    ...(codex.available ? codex.sessions : []).map((s) =>
      row('codex', s.id, s.first_prompt, `Codex · ${s.running ? 'running' : 'stopped'} · ${s.cwd ?? 'n/a'}`, s.first_prompt),
    ),
    ...(antigravity.available ? antigravity.sessions : []).map((s) =>
      row('antigravity', s.id, s.title, `Antigravity · ${s.status} · ${s.cwd ?? 'n/a'}`, s.preview ?? ''),
    ),
  ]
}

/** In this order when nothing is typed and nothing has been opened yet. */
export function buildItems({ pages, portfolio, office, board, agents, chats }: PaletteData): PaletteItem[] {
  const items: PaletteItem[] = pages.map((p) => ({
    id: `page:${p.to}`,
    kind: 'page',
    label: p.label,
    detail: p.key ? `Page · key ${p.key}` : 'Page',
    keywords: p.to,
    target: route(p.to, false),
  }))

  const noRegistry = !!registryUnread(portfolio?.errors)
  for (const p of portfolio?.projects ?? []) {
    items.push({
      id: `project:${p.slug}`,
      kind: 'project',
      label: p.name,
      detail: noRegistry ? 'status unknown · priority unknown' : `${p.status} · priority ${p.priority ?? 'n/a'}`,
      keywords: `${p.slug} ${p.mission}`,
      target: route(withQuery('/projects', { project: p.slug })),
    })
  }

  const rooms = new Map((office?.rooms ?? []).map((r) => [r.id, r.name]))
  for (const s of office?.staff ?? []) {
    const chief = s.slug === office?.chief_of_staff
    const target = route(withQuery('/team', { pane: 'office', staff: s.slug }))
    items.push({
      id: `staff:${s.slug}`,
      kind: 'staff',
      label: s.name,
      detail: [s.title, chief ? ORCHESTRATOR : (rooms.get(s.room) ?? 'n/a'), s.status].join(' · '),
      keywords: chief ? `${s.slug} orchestrator` : s.slug,
      target,
    })
    // A job opens on its person's card, which holds the task, the report and the verdict.
    if (s.job) {
      items.push({
        id: `job:${s.job.name}`,
        kind: 'job',
        label: short(s.job.task || s.job.name),
        detail: `${s.name} · ${s.job.state} · ${s.job.runtime || 'n/a'} · ${s.job.project ?? 'n/a'}`,
        keywords: `${s.job.name} ${s.job.lane ?? ''}`,
        target,
      })
    }
  }

  const boards = new Map((board?.boards ?? []).map((b) => [b.slug, b.name]))
  const listed = new Set(items.map((i) => i.id))
  for (const t of board?.available ? board.tasks : []) {
    // A staff job's card has the id `dispatch:<job>`; skip it when the Office already listed that job.
    if ('source' in t && t.source === 'dispatch' && listed.has(`job:${t.id.replace(/^dispatch:/, '')}`)) continue
    items.push({
      id: `card:${t.board}:${t.id}`,
      kind: 'card',
      label: t.title,
      detail: `${t.status} · ${boards.get(t.board) ?? t.board} · ${t.assignee ?? 'unassigned'}`,
      keywords: `${t.id} ${t.summary ?? ''}`,
      // The board has no card panel: its filter (the id) is what brings the card up.
      target: route(withQuery('/work', { pane: 'board', q: t.id }), false),
    })
  }

  if (agents) items.push(...agentRows(agents))

  for (const c of chats ?? []) {
    items.push({
      id: `chat:${c.id}`,
      kind: 'chat',
      label: c.title,
      detail: `Chat with ${ORCHESTRATOR}`,
      keywords: 'orchestrator',
      target: { type: 'chat', id: c.id },
    })
  }

  return [...new Map(items.map((i) => [i.id, i])).values()]
}
