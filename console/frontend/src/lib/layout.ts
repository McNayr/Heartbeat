/**
 * Radial force layout for the project map. Deterministic (d3-force's
 * default LCG) so tests and screenshots are stable.
 *
 * Centre = Heartbeat hub. Ranked projects sit on rings by priority tier,
 * unranked on an outer ring, paused on the outermost one. Node size grows
 * with priority (P1 largest).
 */
import { forceCollide, forceManyBody, forceRadial, forceSimulation, forceX, forceY, type SimulationNodeDatum } from 'd3-force'
import type { Project } from '../api/types'

export const HUB_ID = '__heartbeat__'
export const HUB_SIZE = 112

export interface LayoutNode extends SimulationNodeDatum {
  id: string
  size: number
  ring: number
  project: Project | null
}

export interface GraphNode {
  id: string
  x: number
  y: number
  size: number
  project: Project | null
}

export interface GraphEdge {
  id: string
  source: string
  target: string
  status: Project['status']
}

export interface Graph {
  nodes: GraphNode[]
  edges: GraphEdge[]
}

export function nodeSize(p: Project): number {
  if (p.status === 'paused') return 44
  if (p.priority == null) return 52
  return Math.max(48, Math.min(96, 96 - (p.priority - 1) * 4))
}

export function ringRadius(p: Project): number {
  if (p.status === 'paused') return 500
  if (p.priority == null) return 440
  if (p.priority <= 3) return 190
  if (p.priority <= 8) return 300
  return 390
}

export function buildGraph(projects: Project[]): Graph {
  const hub: LayoutNode = { id: HUB_ID, size: HUB_SIZE, ring: 0, project: null, fx: 0, fy: 0, x: 0, y: 0 }

  // Seed each ring with evenly spaced angles (per ring, not per index) so the
  // simulation only resolves collisions instead of discovering the spread.
  const byRing = new Map<number, Project[]>()
  for (const p of projects) {
    const r = ringRadius(p)
    byRing.set(r, [...(byRing.get(r) ?? []), p])
  }
  const seed = new Map<string, { x: number; y: number }>()
  let ringIndex = 0
  for (const [r, members] of [...byRing.entries()].sort((a, b) => a[0] - b[0])) {
    const offset = -Math.PI / 2 + ringIndex * 0.6
    members.forEach((p, j) => {
      const angle = offset + (j / members.length) * Math.PI * 2
      seed.set(p.slug, { x: Math.cos(angle) * r, y: Math.sin(angle) * r })
    })
    ringIndex += 1
  }

  const nodes: LayoutNode[] = [
    hub,
    ...projects.map((p) => {
      const s = seed.get(p.slug) ?? { x: 0, y: 0 }
      return { id: p.slug, size: nodeSize(p), ring: ringRadius(p), project: p, x: s.x, y: s.y }
    }),
  ]

  const sim = forceSimulation(nodes)
    .force('radial', forceRadial<LayoutNode>((d) => d.ring, 0, 0).strength(1))
    .force('charge', forceManyBody<LayoutNode>().strength(-120))
    .force('collide', forceCollide<LayoutNode>((d) => d.size / 2 + 34).iterations(3))
    .force('x', forceX(0).strength(0.005))
    .force('y', forceY(0).strength(0.005))
    .stop()

  sim.tick(260)

  return {
    nodes: nodes.map((n) => ({ id: n.id, x: n.x ?? 0, y: n.y ?? 0, size: n.size, project: n.project })),
    edges: projects.map((p) => ({ id: `e-${p.slug}`, source: HUB_ID, target: p.slug, status: p.status })),
  }
}
