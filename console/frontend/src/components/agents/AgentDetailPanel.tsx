import { useAgentDetail } from '../../api/queries'
import type { AgentDetail, AntigravitySession, ClaudeCodeSession, CodexSession, HerdrAgent, HermesSession, TranscriptEntry, TranscriptRole } from '../../api/types'
import { useUi } from '../../state/ui'
import { cn } from '../../lib/cn'
import { herdrTone, sessionTone } from '../../lib/status'
import { absoluteTime, clockTime, relativeTime } from '../../lib/time'
import { Chip } from '../ui/Chip'
import { ErrorState, LoadingState } from '../ui/EmptyState'
import { KeyValue, Section, SidePanel } from '../ui/SidePanel'
import { agyStateTitle, agyTone } from './agyTone'

const ROLE_STYLE: Record<TranscriptRole, { label: string; cls: string; bar: string }> = {
  user: { label: 'user', cls: 'text-accent-strong', bar: 'bg-accent' },
  assistant: { label: 'assistant', cls: 'text-fg', bar: 'bg-active' },
  tool: { label: 'tool', cls: 'text-tool', bar: 'bg-tool' },
  system: { label: 'system', cls: 'text-fg-3', bar: 'bg-fg-4' },
}

export function Transcript({ entries }: { entries: TranscriptEntry[] }) {
  if (!entries.length) {
    return <p className="px-4 py-3 text-[12.5px] text-fg-4">No transcript available for this session.</p>
  }
  return (
    <ol className="space-y-2 px-4 py-3 font-mono text-[12px] leading-relaxed" data-testid="transcript" aria-label="Transcript tail">
      {entries.map((e, i) => {
        const role = ROLE_STYLE[e.role] ?? ROLE_STYLE.system
        return (
          <li key={i} className="grid grid-cols-[3px_1fr] gap-2.5" data-role={e.role}>
            <span className={cn('rounded-full', role.bar)} aria-hidden />
            <div className="min-w-0">
              <div className="flex items-baseline gap-2">
                <span className={cn('text-[10.5px] font-semibold tracking-[0.06em] uppercase', role.cls)}>{role.label}</span>
                {e.ts && (
                  <span className="text-[10.5px] text-fg-4" title={absoluteTime(e.ts)}>
                    {clockTime(e.ts)}
                  </span>
                )}
              </div>
              <pre className={cn('mt-0.5 font-mono whitespace-pre-wrap break-words', e.role === 'assistant' ? 'text-fg-2' : e.role === 'user' ? 'text-fg' : 'text-fg-3')}>
                {e.text}
              </pre>
            </div>
          </li>
        )
      })}
    </ol>
  )
}

function isHerdr(d: AgentDetail): d is HerdrAgent & { transcript_tail: TranscriptEntry[] } {
  return 'pane' in d && 'state' in d
}
function isHermes(d: AgentDetail): d is HermesSession & { transcript_tail: TranscriptEntry[] } {
  return 'profile' in d && 'title' in d
}
function isClaude(d: AgentDetail): d is ClaudeCodeSession & { transcript_tail: TranscriptEntry[] } {
  return 'project_dir' in d
}
function isCodex(d: AgentDetail): d is CodexSession & { transcript_tail: TranscriptEntry[] } {
  return 'first_prompt' in d && !('project_dir' in d)
}
function isAntigravity(d: AgentDetail): d is AntigravitySession & { transcript_tail: TranscriptEntry[] } {
  return 'step_count' in d && 'nesting_depth' in d
}

function titleOf(d: AgentDetail): string {
  if (isHerdr(d)) return d.name
  if (isHermes(d)) return d.title || d.id
  if (isClaude(d) || isCodex(d)) return d.first_prompt || d.id
  if (isAntigravity(d)) return d.title || d.id
  return 'Agent'
}

const when = (iso: string | null) => (iso ? `${absoluteTime(iso)} · ${relativeTime(iso)}` : '—')

function Facts({ d }: { d: AgentDetail }) {
  if (isHerdr(d)) {
    const hc = d.backend === 'hc'
    const rows: [string, string, { mono?: boolean }?][] = [
      ['Row', d.role ?? 'agent'],
      ['Backend', hc ? 'herdr-core (hc)' : d.backend === 'legacy' ? 'legacy herdr server' : '—'],
      ['Kind', d.kind],
    ]
    if (hc) {
      rows.push(
        ['Program', d.program ?? '—', { mono: true }],
        ['Status', d.status ?? 'no status reported (plain program or agent without OSC 7501)'],
        ['Lifecycle', d.lifecycle ?? 'live'],
        ['Where', d.where ?? '—'],
        ['Parent', d.parent ?? '—', { mono: true }],
        ['Children', d.children?.length ? d.children.join(', ') : '—', { mono: true }],
      )
    } else {
      rows.push(['Workspace', `${d.workspace} · ${d.tab} · ${d.pane}`])
    }
    if (d.started_at) rows.push(['Started', `${absoluteTime(d.started_at)} · ${relativeTime(d.started_at)}`])
    if (d.last_active_at) rows.push(['Last active', `${absoluteTime(d.last_active_at)} · ${relativeTime(d.last_active_at)}`])
    rows.push(['Cwd', d.cwd, { mono: true }], [hc ? 'Terminal id' : 'Pane id', d.id, { mono: true }])
    return <KeyValue rows={rows} />
  }
  if (isHermes(d)) {
    return (
      <KeyValue
        rows={[
          ['Source', d.source],
          ['Profile', d.profile],
          ['Model', d.model, { mono: true }],
          ['Started', `${absoluteTime(d.started_at)} · ${relativeTime(d.started_at)}`],
          ['Last active', `${absoluteTime(d.last_active_at)} · ${relativeTime(d.last_active_at)}`],
          ['Messages', String(d.message_count)],
          ['Cwd', d.cwd ?? '—', { mono: true }],
          ['Session id', d.id, { mono: true }],
        ]}
      />
    )
  }
  if (isClaude(d)) {
    return (
      <KeyValue
        rows={[
          ['Project dir', d.project_dir, { mono: true }],
          ['Cwd', d.cwd ?? '—', { mono: true }],
          ['Started', `${absoluteTime(d.started_at)} · ${relativeTime(d.started_at)}`],
          ['Last active', `${absoluteTime(d.last_active_at)} · ${relativeTime(d.last_active_at)}`],
          ['Messages', String(d.message_count)],
          ['Session id', d.id, { mono: true }],
        ]}
      />
    )
  }
  if (isCodex(d)) {
    return (
      <KeyValue
        rows={[
          ['Model', d.model ?? '—', { mono: true }],
          ['Cwd', d.cwd ?? '—', { mono: true }],
          ['Started', `${absoluteTime(d.started_at)} · ${relativeTime(d.started_at)}`],
          ['Last active', `${absoluteTime(d.last_active_at)} · ${relativeTime(d.last_active_at)}`],
          ['Messages', String(d.message_count)],
          ['Session id', d.id, { mono: true }],
        ]}
      />
    )
  }
  if (isAntigravity(d)) {
    const rows: [string, string, { mono?: boolean }?][] = [
      ['Status', `${d.status}${d.killed ? ' · killed' : ''}`],
      ['Steps', String(d.step_count)],
      ['Last active', when(d.last_active_at)],
      ['Last input', when(d.last_user_input_at)],
      ['Workspace', d.workspaces.length ? d.workspaces.join(' · ') : '—', { mono: true }],
      ['Project', d.project_id ?? '—', { mono: true }],
    ]
    if (d.preview && d.preview !== d.title) rows.push(['Preview', d.preview])
    if (d.agent_name) rows.push(['Subagent of', `${d.agent_name} · parent ${d.parent_id ?? '—'}`, { mono: true }])
    rows.push(['Conversation id', d.id, { mono: true }])
    return <KeyValue rows={rows} />
  }
  return null
}

function StateChip({ d }: { d: AgentDetail }) {
  if (isHerdr(d)) return <Chip tone={herdrTone[d.state] ?? herdrTone.unknown} pulse={d.state === 'working'} />
  if (isHermes(d)) return <Chip tone={d.active ? sessionTone.active : sessionTone.ended} pulse={d.active} />
  if (isClaude(d) || isCodex(d)) return <Chip tone={d.running ? sessionTone.running : sessionTone.stopped} pulse={d.running} />
  if (isAntigravity(d)) return <Chip tone={agyTone(d)} pulse={d.active} title={agyStateTitle(d)} />
  return null
}

const SOURCE_LABEL = { herdr: 'Herdr', hermes: 'Hermes', claude_code: 'Claude Code', codex: 'Codex', antigravity: 'Antigravity' } as const

export function AgentDetailPanel() {
  const { selectedAgent, selectAgent } = useUi()
  const detail = useAgentDetail(selectedAgent?.source ?? null, selectedAgent?.id ?? null)
  if (!selectedAgent) return null
  const d = detail.data

  return (
    <SidePanel
      open
      onClose={() => selectAgent(null)}
      testId="agent-detail"
      width={520}
      title={d ? titleOf(d) : selectedAgent.id}
      subtitle={`${SOURCE_LABEL[selectedAgent.source]} · ${selectedAgent.id}`}
      header={
        d && (
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            <StateChip d={d} />
            {isHerdr(d) && d.last_output.length > 0 && (
              <span className="min-w-0 truncate font-mono text-[11px] text-fg-3" title={d.last_output.join('\n')}>
                {d.last_output.at(-1)}
              </span>
            )}
          </div>
        )
      }
    >
      {detail.isLoading && <LoadingState className="px-4 py-4" label="Reading transcript…" />}
      {detail.isError && <ErrorState error={detail.error} what="agent detail" className="m-4" />}
      {d && (
        <div className="divide-y divide-line anim-fade-up">
          <Section title="Facts">
            <Facts d={d} />
          </Section>
          {isHerdr(d) && d.last_output.length > 0 && (
            <Section title="Last output">
              <pre className="rounded-md border border-line bg-black/40 p-2.5 font-mono text-[11.5px] whitespace-pre-wrap text-fg-2">{d.last_output.join('\n')}</pre>
            </Section>
          )}
          <section>
            <div className="flex items-center justify-between px-4 pt-3">
              <h3 className="text-micro text-fg-3">Transcript tail</h3>
              <span className="font-mono text-[10.5px] text-fg-4">{d.transcript_tail.length} entries</span>
            </div>
            {isAntigravity(d) && !d.transcript_tail.length ? (
              <p className="px-4 py-3 text-[12.5px] text-fg-4">
                agy keeps each step as a protobuf blob in conversations/&lt;id&gt;.db. Those blobs are not decoded here, so there is no transcript; open the conversation in agy to read it.
              </p>
            ) : (
              <Transcript entries={d.transcript_tail} />
            )}
          </section>
        </div>
      )}
    </SidePanel>
  )
}