import { memo, useEffect, useMemo, useRef, useState, type RefObject } from 'react'
import {
  Background,
  BackgroundVariant,
  BaseEdge,
  Handle,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useInternalNode,
  useReactFlow,
  type Edge,
  type EdgeProps,
  type Node,
  type NodeProps,
  type NodeTypes,
  type EdgeTypes,
} from '@xyflow/react'
import { Activity, Maximize2 } from 'lucide-react'
import type { BoardTask, Portfolio, Project } from '../../api/types'
import { buildGraph, HUB_ID, HUB_SIZE, nodeSize } from '../../lib/layout'
import { matchesSearch } from '../../lib/search'
import { autonomyUnread, projectUnread, registryUnread, statusUnknownTone, type ProjectUnread } from '../../lib/projectUnread'
import { autonomyLabel, projectTone } from '../../lib/status'
import { cn } from '../../lib/cn'
import { relativeTime } from '../../lib/time'
import { useTheme } from '../../themes/theme'
import { BLOCKED_UNKNOWN, blockedAtLeast, blockedByProject } from '../shell/boardUnread'

// ----------------------------------------------------------------- types

type ProjectNodeData = {
  project: Project
  size: number
  selected: boolean
  dimmed: boolean
  hovered: boolean
  attention: number
  unknown: boolean
  unread: ProjectUnread
}
type HubNodeData = { count: number; mode: string; workspace: string }

type ProjectNode = Node<ProjectNodeData, 'project'>
type HubNode = Node<HubNodeData, 'hub'>
type MapNode = ProjectNode | HubNode
type MapEdge = Edge<Record<string, never>, 'radial'>

// ----------------------------------------------------------------- nodes

function ringStyle(level: number | null, color: string, selected: boolean): string {
  // Autonomy ring: thicker with each certified level; selection adds an accent halo.
  const w = level == null ? 0 : 1 + level
  const parts: string[] = []
  if (w > 0) parts.push(`0 0 0 3px var(--color-canvas), 0 0 0 ${3 + w}px color-mix(in srgb, ${color} 55%, transparent)`)
  if (selected) parts.push(`0 0 0 ${6 + w}px var(--color-canvas), 0 0 0 ${8 + w}px var(--color-accent)`)
  parts.push(`0 0 24px -6px color-mix(in srgb, ${color} 70%, transparent)`)
  return parts.join(', ')
}

const ProjectNodeView = memo(function ProjectNodeView({ data }: NodeProps<ProjectNode>) {
  const { project: p, size, selected, dimmed, hovered, attention, unknown, unread } = data
  const tone = unread.registry ? statusUnknownTone : projectTone[p.status]
  const label = p.name
  return (
    <div
      className={cn('nopan relative transition-opacity duration-200', dimmed && 'opacity-25')}
      style={{ width: size, height: size }}
      data-testid="project-node"
      data-slug={p.slug}
      data-status={p.status}
      aria-label={unread.registry ? `${p.name}, priority unknown, status unknown` : `${p.name}, priority ${p.priority ?? 'unranked'}, ${p.status}`}
    >
      <Handle type="target" position={Position.Top} isConnectable={false} />
      <div
        className={cn('flex size-full items-center justify-center rounded-full border-2 transition-transform duration-200', hovered && 'scale-[1.06]')}
        style={{
          borderColor: tone.color,
          background: `radial-gradient(circle at 35% 30%, color-mix(in srgb, ${tone.color} 30%, transparent), color-mix(in srgb, ${tone.color} 8%, var(--color-panel)) 70%)`,
          boxShadow: ringStyle(p.autonomy_level, tone.color, selected),
        }}
      >
        <span className="font-mono text-[11px] font-semibold" style={{ color: tone.color }}>
          {p.priority != null ? `P${p.priority}` : p.status === 'paused' ? '⏸' : '?'}
        </span>
      </div>
      {unknown && attention === 0 && (
        <span
          aria-label={BLOCKED_UNKNOWN}
          title={BLOCKED_UNKNOWN}
          className="absolute -top-1 -right-1 flex h-[18px] min-w-[18px] items-center justify-center rounded-full border-2 border-unranked bg-panel px-1 font-mono text-[10px] font-bold text-unranked"
        >
          ?
        </span>
      )}
      {attention > 0 && (
        <span
          aria-label={unknown ? blockedAtLeast(attention) : `${attention} blocked task${attention === 1 ? '' : 's'}`}
          title={unknown ? blockedAtLeast(attention) : undefined}
          className="absolute -top-1 -right-1 flex h-[18px] min-w-[18px] items-center justify-center rounded-full border-2 border-canvas bg-attention px-1 font-mono text-[10px] font-bold text-on-attention anim-attention"
        >
          {attention}
          {unknown && '+'}
        </span>
      )}
      <div
        className={cn(
          'pointer-events-none absolute top-full left-1/2 mt-1.5 -translate-x-1/2 text-center text-[11.5px] leading-tight font-medium whitespace-nowrap',
          selected || hovered ? 'text-fg' : 'text-fg-2',
        )}
      >
        {label}
      </div>
      {hovered && !selected && <NodeTooltip project={p} attention={attention} unknown={unknown} unread={unread} />}
    </div>
  )
})

function NodeTooltip({ project: p, attention, unknown, unread }: { project: Project; attention: number; unknown: boolean; unread: ProjectUnread }) {
  const tone = unread.registry ? statusUnknownTone : projectTone[p.status]
  return (
    <div
      role="tooltip"
      className="glass-strong pointer-events-none absolute top-0 left-full z-50 ml-3 w-[280px] rounded-card p-3 text-left anim-fade-up"
    >
      <div className="flex items-center gap-2">
        <span className="size-2 rounded-full" style={{ background: tone.color }} aria-hidden />
        <span className="text-[13px] font-semibold text-fg">{p.name}</span>
        <span className="ml-auto font-mono text-[10.5px] text-fg-3">{unread.registry ? 'status unknown' : p.priority != null ? `P${p.priority}` : p.status}</span>
      </div>
      <p className="mt-1.5 text-[12px] leading-relaxed text-fg-2 clamp-3">{p.mission || (unread.brief ? 'Mission unknown: the brief could not be read.' : 'No mission recorded.')}</p>
      <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-fg-3">
        <span>{autonomyLabel(p.autonomy_level, !!unread.autonomy)}</span>
        {p.last_review ? <span>reviewed {relativeTime(p.last_review)}</span> : unread.brief && <span>review unknown</span>}
        {p.git && (
          <span className="font-mono">
            {p.git.branch}
            {p.git.dirty === null ? ' · clean or dirty unknown: git status could not be read' : p.git.dirty ? ' ●' : ''}
            {unread.unconfirmed ? ' · unconfirmed' : ''}
          </span>
        )}
        {attention > 0 ? (
          <span className="text-attention">{`${attention}${unknown ? '+' : ''} blocked`}</span>
        ) : (
          unknown && <span className="text-unranked">blocked unknown</span>
        )}
      </div>
      <div className="mt-2 text-[10.5px] text-fg-4">click to open context</div>
    </div>
  )
}

const HubNodeView = memo(function HubNodeView({ data }: NodeProps<HubNode>) {
  return (
    <div className="nopan relative" style={{ width: HUB_SIZE, height: HUB_SIZE }} data-testid="hub-node" aria-label="Heartbeat hub">
      <Handle type="source" position={Position.Bottom} isConnectable={false} />
      <div
        className="flex size-full flex-col items-center justify-center rounded-full border border-accent/50"
        style={{
          background: 'radial-gradient(circle at 40% 35%, color-mix(in srgb, var(--color-accent) 35%, transparent), color-mix(in srgb, var(--color-accent) 8%, transparent) 60%, var(--color-panel) 100%)',
          boxShadow: '0 0 0 6px var(--color-canvas), 0 0 0 7px color-mix(in srgb, var(--color-accent) 25%, transparent), 0 0 60px -10px color-mix(in srgb, var(--color-accent) 60%, transparent)',
        }}
      >
        <Activity className="size-5 text-accent-strong anim-pulse" aria-hidden />
        <span className="mt-1 text-[12px] font-semibold tracking-[-0.01em] text-fg">Heartbeat</span>
        <span className="font-mono text-[10px] text-fg-3">
          {data.mode} · {data.count}
        </span>
      </div>
    </div>
  )
})

// ----------------------------------------------------------------- edges

function RadialEdge({ id, source, target }: EdgeProps<MapEdge>) {
  const s = useInternalNode(source)
  const t = useInternalNode(target)
  if (!s || !t) return null
  const sw = s.measured?.width ?? s.width ?? HUB_SIZE
  const sh = s.measured?.height ?? s.height ?? HUB_SIZE
  const tw = t.measured?.width ?? t.width ?? 48
  const th = t.measured?.height ?? t.height ?? 48
  const sx = s.internals.positionAbsolute.x + sw / 2
  const sy = s.internals.positionAbsolute.y + sh / 2
  const tx = t.internals.positionAbsolute.x + tw / 2
  const ty = t.internals.positionAbsolute.y + th / 2
  const dx = tx - sx
  const dy = ty - sy
  const len = Math.hypot(dx, dy) || 1
  const ux = dx / len
  const uy = dy / len
  const x1 = sx + ux * (sw / 2 + 8)
  const y1 = sy + uy * (sh / 2 + 8)
  const x2 = tx - ux * (tw / 2 + 8)
  const y2 = ty - uy * (th / 2 + 8)
  return <BaseEdge id={id} path={`M ${x1} ${y1} L ${x2} ${y2}`} interactionWidth={0} />
}

const nodeTypes: NodeTypes = { project: ProjectNodeView, hub: HubNodeView }
const edgeTypes: EdgeTypes = { radial: RadialEdge }

// ------------------------------------------------------------------- map

export interface ProjectMapProps {
  portfolio: Portfolio
  tasks?: BoardTask[]
  /** True when the projects' blocked cards could not all be counted. */
  cardsUnknown?: boolean
  selected: string | null
  search?: string
  onSelect: (slug: string) => void
}

const FIT_PADDING = 0.12

function FitButton() {
  const rf = useReactFlow()
  return (
    <button
      type="button"
      onClick={() => rf.fitView({ padding: FIT_PADDING, duration: 250 })}
      aria-label="Fit map to view"
      title="Fit to view"
      className="glass flex size-7 items-center justify-center rounded-md text-fg-3 transition-colors duration-150 hover:text-fg"
    >
      <Maximize2 className="size-3.5" aria-hidden />
    </button>
  )
}

/**
 * Keep the whole graph in view: refit on mount, whenever the node set changes and
 * whenever the container is resized (window resize, drawer/rail layout shifts).
 * The `fitView` prop only fits once at init, with whatever size the container had
 * at that moment — at 1440×900 that left the graph small in the top-left corner.
 * Fits run one frame later so React Flow's own resize handler has stored the new
 * container size first; node positions (the radial layout) never change.
 */
function useFitOnResize(container: RefObject<HTMLDivElement | null>, nodeCount: number) {
  const rf = useReactFlow()
  useEffect(() => {
    const el = container.current
    if (!el) return
    let frame = 0
    const fit = () => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(() => void rf.fitView({ padding: FIT_PADDING, duration: 200 }))
    }
    fit()
    if (typeof ResizeObserver === 'undefined') return () => cancelAnimationFrame(frame)
    const observer = new ResizeObserver(fit)
    observer.observe(el)
    return () => {
      cancelAnimationFrame(frame)
      observer.disconnect()
    }
  }, [rf, container, nodeCount])
}

/** `counts` is null when PROJECTS.md, which holds every status and priority, was not read. */
function Legend({ counts, ringUnknown }: { counts: Record<Project['status'], number> | null; ringUnknown: boolean }) {
  return (
    <div data-testid="map-legend" className="glass pointer-events-none absolute bottom-3 left-3 z-10 rounded-card px-3 py-2 text-[11px] text-fg-3">
      <div className="flex items-center gap-3">
        {!counts && <span>status unknown</span>}
        {counts && (['active', 'unranked', 'paused'] as const).map((s) => (
          <span key={s} className="flex items-center gap-1.5">
            <span className="size-2 rounded-full" style={{ background: projectTone[s].color }} aria-hidden />
            {s} <span className="font-mono text-fg-4">{counts[s]}</span>
          </span>
        ))}
      </div>
      <div className="mt-1 flex items-center gap-3 text-fg-4">
        <span>{counts ? 'size = priority' : 'size unknown'}</span>
        <span>{ringUnknown ? 'ring unknown' : 'ring = autonomy'}</span>
        <span className="flex items-center gap-1">
          <span className="size-2 rounded-full bg-attention" aria-hidden /> blocked
        </span>
      </div>
    </div>
  )
}

function ProjectMapInner({ portfolio, tasks = [], cardsUnknown = false, selected, search = '', onSelect }: ProjectMapProps) {
  const [hovered, setHovered] = useState<string | null>(null)
  const containerRef = useRef<HTMLDivElement>(null)
  const { resolved: colorMode } = useTheme()
  const projects = portfolio.projects
  useFitOnResize(containerRef, projects.length)

  const blockedBySlug = useMemo(() => blockedByProject(tasks), [tasks])

  const graph = useMemo(() => buildGraph(projects), [projects])

  const nodes = useMemo<MapNode[]>(
    () =>
      graph.nodes.map((n) => {
        if (!n.project) {
          const hub: HubNode = {
            id: HUB_ID,
            type: 'hub',
            position: { x: n.x - HUB_SIZE / 2, y: n.y - HUB_SIZE / 2 },
            width: HUB_SIZE,
            height: HUB_SIZE,
            draggable: false,
            data: { count: projects.length, mode: portfolio.mode, workspace: portfolio.workspace },
          }
          return hub
        }
        const p = n.project
        const size = nodeSize(p)
        const isHovered = hovered === p.slug
        const node: ProjectNode = {
          id: p.slug,
          type: 'project',
          position: { x: n.x - size / 2, y: n.y - size / 2 },
          width: size,
          height: size,
          zIndex: isHovered ? 1000 : selected === p.slug ? 10 : 1,
          data: {
            project: p,
            size,
            selected: selected === p.slug,
            dimmed: !matchesSearch(p, search),
            hovered: isHovered,
            attention: blockedBySlug.get(p.slug) ?? 0,
            unknown: cardsUnknown,
            unread: projectUnread(p, portfolio.errors),
          },
        }
        return node
      }),
    [graph, hovered, selected, search, blockedBySlug, cardsUnknown, projects.length, portfolio.mode, portfolio.workspace, portfolio.errors],
  )

  const edges = useMemo<MapEdge[]>(
    () =>
      graph.edges.map((e) => ({
        id: e.id,
        source: e.source,
        target: e.target,
        type: 'radial',
        className: e.status === 'active' ? 'edge-active' : e.status === 'paused' ? 'edge-paused' : undefined,
        data: {},
      })),
    [graph],
  )

  const counts = useMemo(
    () =>
      projects.reduce(
        (acc, p) => {
          acc[p.status] += 1
          return acc
        },
        { active: 0, unranked: 0, paused: 0 } as Record<Project['status'], number>,
      ),
    [projects],
  )

  return (
    <div ref={containerRef} className="relative size-full" data-testid="project-map">
      <ReactFlow<MapNode, MapEdge>
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        edgeTypes={edgeTypes}
        colorMode={colorMode}
        fitView
        fitViewOptions={{ padding: 0.12 }}
        minZoom={0.3}
        maxZoom={1.8}
        nodesConnectable={false}
        nodesDraggable={false}
        elementsSelectable={false}
        panOnScroll
        zoomOnScroll={false}
        zoomOnPinch
        zoomOnDoubleClick={false}
        onNodeClick={(_, node) => {
          if (node.type === 'project') onSelect(node.id)
        }}
        onNodeMouseEnter={(_, node) => node.type === 'project' && setHovered(node.id)}
        onNodeMouseLeave={() => setHovered(null)}
        onPaneClick={() => setHovered(null)}
        aria-label="Project map"
      >
        <Background variant={BackgroundVariant.Dots} gap={28} size={1} color="var(--color-line-strong)" />
      </ReactFlow>
      <div className="absolute top-3 right-3 z-10 flex items-center gap-2">
        <FitButton />
      </div>
      <Legend counts={registryUnread(portfolio.errors) ? null : counts} ringUnknown={!!autonomyUnread(portfolio.errors)} />
    </div>
  )
}

export function ProjectMap(props: ProjectMapProps) {
  return (
    <ReactFlowProvider>
      <ProjectMapInner {...props} />
    </ReactFlowProvider>
  )
}
