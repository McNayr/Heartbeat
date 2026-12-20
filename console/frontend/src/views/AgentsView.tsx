import { useMemo, useState } from 'react'
import { Bot, Cpu, Orbit, Radio, Terminal, type LucideIcon } from 'lucide-react'
import { useAgents } from '../api/queries'
import type { AgentSource, AgentsResponse, AntigravitySession, ClaudeCodeSession, CodexSession, HerdrAgent, HermesSession } from '../api/types'
import { AgentDetailPanel } from '../components/agents/AgentDetailPanel'
import { ApprovalControls } from '../components/agents/ApprovalControls'
import { agyStateTitle, agyTone } from '../components/agents/agyTone'
import { Chip } from '../components/ui/Chip'
import { EmptyState, ErrorState, LoadingState } from '../components/ui/EmptyState'
import { Tabs } from '../components/ui/Tabs'
import { cn } from '../lib/cn'
import { herdrTone, lifecycleTone, sessionTone } from '../lib/status'
import { absoluteTime, relativeTime } from '../lib/time'
import { useUi } from '../state/ui'

const SOURCE_META: Record<AgentSource, { label: string; icon: LucideIcon }> = {
  herdr: { label: 'Herdr', icon: Radio },
  hermes: { label: 'Hermes', icon: Bot },
  claude_code: { label: 'Claude Code', icon: Terminal },
  codex: { label: 'Codex', icon: Cpu },
  antigravity: { label: 'Antigravity', icon: Orbit },
}
const SOURCE_ORDER: AgentSource[] = ['herdr', 'hermes', 'claude_code', 'codex', 'antigravity']

function countFor(data: AgentsResponse | undefined, src: AgentSource): number | null {
  if (!data) return null
  if (src === 'herdr') return data.herdr.available ? data.herdr.agents.length : null
  const block = data[src]
  return block.available ? block.sessions.length : null
}

function shortPath(p: string | null | undefined): string {
  if (!p) return '—'
  return p.replace(/^\/home\/[^/]+/, '~')
}

function q(s: string, needle: string): boolean {
  return s.toLowerCase().includes(needle)
}

// ---------------------------------------------------------- row helpers

function Row({ onClick, selected, children, testId, label, role, backend, lifecycle, after }: { onClick: () => void; selected: boolean; children: React.ReactNode; testId: string; label: string; role?: string; backend?: string; lifecycle?: string; after?: React.ReactNode }) {
  return (
    <li>
      <button
        type="button"
        onClick={onClick}
        aria-pressed={selected}
        aria-label={label}
        data-testid={testId}
        data-role={role}
        data-backend={backend}
        data-lifecycle={lifecycle}
        className={cn(
          'grid w-full items-center gap-3 rounded-md border border-transparent px-3 py-2 text-left transition-colors duration-150 hover:border-line hover:bg-white/[0.035]',
          selected && 'border-accent/50 bg-accent-soft',
          lifecycle === 'finished' && 'opacity-60',
        )}
        style={{ gridTemplateColumns: 'minmax(0,1.1fr) max-content minmax(0,1fr) max-content max-content' }}
      >
        {children}
      </button>
      {after}
    </li>
  )
}

function Head({ cols }: { cols: string[] }) {
  return (
    <div
      className="grid gap-3 px-3 pb-1 text-micro text-fg-4"
      style={{ gridTemplateColumns: 'minmax(0,1.1fr) max-content minmax(0,1fr) max-content max-content' }}
      aria-hidden
    >
      {cols.map((c) => (
        <span key={c}>{c}</span>
      ))}
    </div>
  )
}

function Meta({ children, mono = false, title }: { children: React.ReactNode; mono?: boolean; title?: string }) {
  return (
    <span className={cn('min-w-0 truncate text-[12px] text-fg-3', mono && 'font-mono text-[11.5px]')} title={title}>
      {children}
    </span>
  )
}

function When({ iso }: { iso: string | null }) {
  return (
    <span className="font-mono text-[11.5px] whitespace-nowrap text-fg-3" title={absoluteTime(iso)}>
      {relativeTime(iso)}
    </span>
  )
}

function Count({ n }: { n: number }) {
  return (
    <span className="font-mono text-[11.5px] whitespace-nowrap text-fg-4" title={`${n} messages`}>
      {n} msg
    </span>
  )
}

// ------------------------------------------------------------ per-source

function HerdrList({ agents, search }: { agents: HerdrAgent[]; search: string }) {
  const { selectedAgent, selectAgent } = useUi()
  const rows = agents.filter((a) => !search || [a.name, a.kind, a.workspace, a.cwd, a.state, a.role ?? '', a.program ?? '', a.where ?? '', a.lifecycle ?? '', a.activity ?? '', ...a.last_output].some((v) => q(v, search)))
  if (!rows.length) return <EmptyState icon={Radio} title={search ? 'No Herdr terminals match' : 'No Herdr terminals'} detail={search ? undefined : 'Herdr is running but has no open terminals yet.'} hint="hc run --bg --name helper --cwd $HEARTBEAT_HOME/console hermes" />
  return (
    <>
      <Head cols={['terminal', 'status', 'where · pane · cwd', 'program', 'last output · active']} />
      <ul className="space-y-0.5">
        {rows.map((a) => {
          const role = a.role ?? 'agent'
          const lifecycle = a.lifecycle
          return (
            <Row key={a.id} testId="agent-row" role={role} backend={a.backend} lifecycle={lifecycle} label={`${a.name} (${role}, ${a.state}${lifecycle ? `, ${lifecycle}` : ''})`} selected={selectedAgent?.id === a.id && selectedAgent.source === 'herdr'} onClick={() => selectAgent({ source: 'herdr', id: a.id })} after={<ApprovalControls agent={a} />}>
              <span className="flex min-w-0 items-center gap-2">
                <span className="min-w-0 truncate text-[13px] font-medium text-fg">{a.name}</span>
                <Chip dot={false} data-testid="herdr-role" className={cn('shrink-0 font-mono', role === 'pane' && 'text-fg-3 border-dashed')} title={role === 'pane' ? 'Plain terminal/pane: no coding agent detected' : 'A coding agent runs here'}>
                  {role}
                </Chip>
                {lifecycle === 'finished' && <Chip dot={false} tone={lifecycleTone.finished} className="shrink-0" title="The program exited; hc keeps the terminal until it is removed" />}
              </span>
              <span className="flex items-center gap-1.5">
                <Chip tone={herdrTone[a.state] ?? herdrTone.unknown} pulse={a.state === 'working'} data-testid="herdr-state" title={a.backend === 'hc' && a.status == null ? 'The program reports no OSC 7501 status (never guessed from the screen)' : undefined} />
              </span>
              <Meta mono title={`${a.where ?? `${a.workspace} · ${a.tab}`} · ${a.pane} · ${a.cwd}`}>
                {a.where ?? ([a.workspace, a.tab].filter(Boolean).join(' · ') || '—')} · {a.pane} · {shortPath(a.cwd)}
              </Meta>
              <Chip dot={false} title={a.program && a.program !== a.kind ? `${a.program} (${a.kind})` : a.kind}>
                {a.program ?? a.kind}
              </Chip>
              <span className="flex min-w-0 max-w-[38ch] items-center gap-2">
                <Meta mono title={a.last_output.join('\n')}>
                  {a.last_output.at(-1) ?? '—'}
                </Meta>
                {a.last_active_at && <When iso={a.last_active_at} />}
              </span>
            </Row>
          )
        })}
      </ul>
    </>
  )
}

function HermesList({ sessions, search }: { sessions: HermesSession[]; search: string }) {
  const { selectedAgent, selectAgent } = useUi()
  const rows = sessions.filter((s) => !search || [s.title, s.source, s.profile, s.model, s.cwd ?? ''].some((v) => q(v, search)))
  if (!rows.length) return <EmptyState icon={Bot} title={search ? 'No Hermes sessions match' : 'No Hermes sessions'} detail={search ? undefined : '~/.hermes/state.db has no sessions yet.'} />
  return (
    <>
      <Head cols={['session', 'state', 'profile / model / cwd', 'messages', 'last active']} />
      <ul className="space-y-0.5">
        {rows.map((s) => (
          <Row key={s.id} testId="agent-row" label={`${s.title} (${s.active ? 'active' : 'ended'})`} selected={selectedAgent?.id === s.id && selectedAgent.source === 'hermes'} onClick={() => selectAgent({ source: 'hermes', id: s.id })}>
            <span className="flex min-w-0 items-center gap-2">
              <span className="min-w-0 truncate text-[13px] font-medium text-fg">{s.title || s.id}</span>
              <Chip dot={false} className="shrink-0 font-mono">
                {s.source}
              </Chip>
            </span>
            <Chip tone={s.active ? sessionTone.active : sessionTone.ended} pulse={s.active} />
            <Meta mono title={`${s.profile} · ${s.model} · ${s.cwd ?? ''}`}>
              {s.profile} · {s.model.replace(/^.*\//, '')} · {shortPath(s.cwd)}
            </Meta>
            <Count n={s.message_count} />
            <When iso={s.last_active_at} />
          </Row>
        ))}
      </ul>
    </>
  )
}

function ClaudeList({ sessions, search }: { sessions: ClaudeCodeSession[]; search: string }) {
  const { selectedAgent, selectAgent } = useUi()
  const rows = sessions.filter((s) => !search || [s.first_prompt, s.cwd ?? '', s.project_dir].some((v) => q(v, search)))
  if (!rows.length) return <EmptyState icon={Terminal} title={search ? 'No Claude Code sessions match' : 'No Claude Code sessions'} detail={search ? undefined : 'No transcripts under ~/.claude/projects.'} />
  return (
    <>
      <Head cols={['first prompt', 'state', 'cwd', 'messages', 'last active']} />
      <ul className="space-y-0.5">
        {rows.map((s) => (
          <Row key={s.id} testId="agent-row" label={`${s.first_prompt} (${s.running ? 'running' : 'stopped'})`} selected={selectedAgent?.id === s.id && selectedAgent.source === 'claude_code'} onClick={() => selectAgent({ source: 'claude_code', id: s.id })}>
            <span className="min-w-0 truncate text-[13px] font-medium text-fg">{s.first_prompt || s.id}</span>
            <Chip tone={s.running ? sessionTone.running : sessionTone.stopped} pulse={s.running} />
            <Meta mono title={s.cwd ?? s.project_dir}>
              {shortPath(s.cwd ?? s.project_dir)}
            </Meta>
            <Count n={s.message_count} />
            <When iso={s.last_active_at} />
          </Row>
        ))}
      </ul>
    </>
  )
}

function CodexList({ sessions, search }: { sessions: CodexSession[]; search: string }) {
  const { selectedAgent, selectAgent } = useUi()
  const rows = sessions.filter((s) => !search || [s.first_prompt, s.cwd ?? '', s.model ?? ''].some((v) => q(v, search)))
  if (!rows.length) return <EmptyState icon={Cpu} title={search ? 'No Codex sessions match' : 'No Codex sessions'} detail={search ? undefined : 'No transcripts under ~/.codex/sessions.'} />
  return (
    <>
      <Head cols={['first prompt', 'state', 'model / cwd', 'messages', 'last active']} />
      <ul className="space-y-0.5">
        {rows.map((s) => (
          <Row key={s.id} testId="agent-row" label={`${s.first_prompt} (${s.running ? 'running' : 'stopped'})`} selected={selectedAgent?.id === s.id && selectedAgent.source === 'codex'} onClick={() => selectAgent({ source: 'codex', id: s.id })}>
            <span className="min-w-0 truncate text-[13px] font-medium text-fg">{s.first_prompt || s.id}</span>
            <Chip tone={s.running ? sessionTone.running : sessionTone.stopped} pulse={s.running} />
            <Meta mono title={`${s.model ?? ''} · ${s.cwd ?? ''}`}>
              {s.model ?? '—'} · {shortPath(s.cwd)}
            </Meta>
            <Count n={s.message_count} />
            <When iso={s.last_active_at} />
          </Row>
        ))}
      </ul>
    </>
  )
}

function Steps({ n }: { n: number }) {
  return (
    <span className="font-mono text-[11.5px] whitespace-nowrap text-fg-4" title={`${n} agy steps (tool calls and messages)`}>
      {n} {n === 1 ? 'step' : 'steps'}
    </span>
  )
}

function AntigravityList({ sessions, search }: { sessions: AntigravitySession[]; search: string }) {
  const { selectedAgent, selectAgent } = useUi()
  const rows = sessions.filter((s) => !search || [s.title, s.preview ?? '', s.status, s.agent_name ?? '', s.id, ...s.workspaces].some((v) => q(v, search)))
  if (!rows.length) return <EmptyState icon={Orbit} title={search ? 'No Antigravity conversations match' : 'No Antigravity conversations'} detail={search ? undefined : '~/.gemini/antigravity-cli/conversation_summaries.db has no conversations yet.'} />
  return (
    <>
      <Head cols={['conversation', 'state', 'workspace', 'steps', 'last active']} />
      <ul className="space-y-0.5">
        {rows.map((s) => {
          const tone = agyTone(s)
          return (
            <Row key={s.id} testId="agent-row" label={`${s.title} (${tone.label})`} selected={selectedAgent?.id === s.id && selectedAgent.source === 'antigravity'} onClick={() => selectAgent({ source: 'antigravity', id: s.id })}>
              <span className="flex min-w-0 items-center gap-2">
                <span className="min-w-0 truncate text-[13px] font-medium text-fg" title={s.preview ?? s.title}>
                  {s.title || s.id}
                </span>
                {s.agent_name && (
                  <Chip dot={false} data-testid="agy-subagent" className="shrink-0 font-mono" title={`Subagent ${s.agent_name} of conversation ${s.parent_id ?? '?'}`}>
                    subagent
                  </Chip>
                )}
              </span>
              <Chip tone={tone} pulse={s.active} title={agyStateTitle(s)} />
              <Meta mono title={s.workspaces.join('\n') || undefined}>
                {shortPath(s.cwd)}
                {s.workspaces.length > 1 ? ` +${s.workspaces.length - 1}` : ''}
              </Meta>
              <Steps n={s.step_count} />
              <When iso={s.last_active_at} />
            </Row>
          )
        })}
      </ul>
    </>
  )
}

/** Source unavailable → designed state with the concrete fix. */
function Unavailable({ source, error }: { source: AgentSource; error?: string | null }) {
  switch (source) {
    case 'herdr':
      return (
        <EmptyState
          icon={Radio}
          tone="warn"
          title="Herdr not running"
          detail={
            <>
              Live terminals come from herdr-core (<span className="font-mono">hc</span>, the runtime behind herdr-app) with the legacy <span className="font-mono">herdr</span> server socket as fallback; neither answered.{' '}
              {error ? <span className="text-fg-3">({error})</span> : null} Session history from Hermes, Claude Code, Codex and Antigravity stays available in the other tabs.
            </>
          }
          hint={
            <>
              hc server status
              <br />
              hc ls
            </>
          }
        />
      )
    case 'hermes':
      return <EmptyState icon={Bot} tone="warn" title="Hermes session store unavailable" detail={error ?? 'Could not read ~/.hermes/state.db.'} hint="ls -la ~/.hermes/state.db" />
    case 'claude_code':
      return <EmptyState icon={Terminal} tone="warn" title="Claude Code history unavailable" detail={error ?? 'Could not read ~/.claude/projects.'} hint="ls ~/.claude/projects" />
    case 'codex':
      return <EmptyState icon={Cpu} tone="warn" title="Codex history unavailable" detail={error ?? 'Could not read ~/.codex/sessions.'} hint="ls ~/.codex/sessions" />
    case 'antigravity':
      return (
        <EmptyState
          icon={Orbit}
          tone="warn"
          title="Antigravity history unavailable"
          detail={error ?? 'Could not read agy’s conversation index.'}
          hint="ls -la ~/.gemini/antigravity-cli/conversation_summaries.db*"
        />
      )
  }
}

export function AgentsView() {
  const agents = useAgents()
  const { search, selectedAgent, selectAgent } = useUi()
  const [tab, setTab] = useState<AgentSource>('hermes')
  const needle = search.trim().toLowerCase()

  const tabs = useMemo(
    () =>
      SOURCE_ORDER.map((src) => {
        const Icon = SOURCE_META[src].icon
        const available = agents.data ? agents.data[src].available : null
        const backend = src === 'herdr' ? agents.data?.herdr.backend : undefined
        return {
          key: src,
          label: (
            <span className="flex items-center gap-1.5">
              <Icon className="size-3.5" aria-hidden />
              {SOURCE_META[src].label}
              {backend && (
                <span
                  data-testid="herdr-backend"
                  title={backend === 'hc' ? 'Rows come from herdr-core (hc), the runtime behind herdr-app' : 'herdr-core is not reachable; rows come from the legacy herdr server socket'}
                  className={cn('rounded-sm border px-1 font-mono text-[10px] leading-4', backend === 'hc' ? 'border-active/40 text-active' : 'border-line text-fg-3')}
                >
                  {backend}
                </span>
              )}
            </span>
          ),
          count: countFor(agents.data, src),
          dotColor: available == null ? undefined : available ? 'var(--color-active)' : 'var(--color-attention)',
        }
      }),
    [agents.data],
  )

  const data = agents.data

  return (
    <section aria-label="Agents view" className="flex size-full flex-col">
      <div className="flex items-center gap-3 border-b border-line px-5 py-2.5">
        <h1 className="text-[14px] font-semibold tracking-[-0.01em] text-fg">Agents</h1>
        {data && (
          <span className="text-[12px] text-fg-3" title={absoluteTime(data.generated_at)}>
            snapshot {relativeTime(data.generated_at)}
          </span>
        )}
        <div className="ml-auto">
          <Tabs<AgentSource> label="Agent sources" value={tab} onChange={(k) => { setTab(k); if (selectedAgent && selectedAgent.source !== k) selectAgent(null) }} items={tabs} />
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto p-4" role="tabpanel" aria-label={`${SOURCE_META[tab].label} agents`} data-testid={`agents-panel-${tab}`}>
        {agents.isLoading && <LoadingState label="Reading agent stores…" />}
        {agents.isError && <ErrorState error={agents.error} what="agents" />}
        {data && !data[tab].available && <Unavailable source={tab} error={data[tab].error} />}
        {data && data[tab].available && tab === 'herdr' && <HerdrList agents={data.herdr.agents} search={needle} />}
        {data && data[tab].available && tab === 'hermes' && <HermesList sessions={data.hermes.sessions} search={needle} />}
        {data && data[tab].available && tab === 'claude_code' && <ClaudeList sessions={data.claude_code.sessions} search={needle} />}
        {data && data[tab].available && tab === 'codex' && <CodexList sessions={data.codex.sessions} search={needle} />}
        {data && data[tab].available && tab === 'antigravity' && <AntigravityList sessions={data.antigravity.sessions} search={needle} />}
      </div>

      <AgentDetailPanel />
    </section>
  )
}
