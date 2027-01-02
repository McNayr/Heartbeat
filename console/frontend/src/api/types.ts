/**
 * Types mirroring docs/API_CONTRACT.md (v1). Keep in sync with the contract;
 * if a field is missing here, add it in the contract first (or note it under
 * "Contract requests" in docs/FRONTEND.md).
 */

import type { ApprovalExplain } from './approvalExplain'

export type SourceKey = 'heartbeat' | 'herdr' | 'hermes' | 'claude_code' | 'codex'

export interface Health {
  ok: boolean
  version: string
  time: string
  /** `orchestrator` and `antigravity` are additive (API_CONTRACT "Implementation notes"): chat bridge configured and
   *  reachable; agy's conversation_summaries.db readable. */
  sources: Record<SourceKey, boolean> & { orchestrator?: boolean; antigravity?: boolean }
}

export type ProjectStatus = 'active' | 'unranked' | 'paused'

export interface ProjectGit {
  branch: string
  /** null: git could not be read, so neither clean nor dirty. */
  dirty: boolean | null
  last_commit_at: string | null
}

export interface Project {
  slug: string
  name: string
  priority: number | null
  status: ProjectStatus
  home: string
  brief_path: string
  mission: string
  state_summary: string
  resume_steps: string[]
  next_moves: string[]
  do_not_assume: string[]
  last_review: string | null
  autonomy_level: number | null
  git: ProjectGit | null
}

export interface Portfolio {
  generated_at: string
  workspace: string
  mode: string
  open_first: string[]
  projects: Project[]
  /** false: the project list could not be read, so `projects` means unknown. Missing (an older server) = true. */
  available?: boolean
  /** What could not be read, each "<what>: <reason>". Missing = none. */
  errors?: string[]
}

export interface ProjectHandoff {
  current_state: string | null
  session_save: string | null
  todo: string | null
  chronology: string | null
  readme: string | null
}

export interface ProjectDetail extends Project {
  handoff: ProjectHandoff
  /** What this reading could not read, as `Portfolio.errors`. Missing = an older server. */
  errors?: string[]
}

export interface GitCommit {
  hash: string
  date: string
  subject: string
}

export interface ProjectContext {
  slug: string
  brief_md: string | null
  readme_md: string | null
  current_state_md: string | null
  session_save_md: string | null
  todo_md: string | null
  chronology_tail_md: string | null
  git: {
    branch: string
    /** null in either field: that git read failed. An empty list means no commit yet. */
    dirty: boolean | null
    last_commits: GitCommit[] | null
  } | null
}

// ---------------------------------------------------------------- agents

export type AgentSource = 'herdr' | 'hermes' | 'claude_code' | 'codex' | 'antigravity'

export type HerdrState = 'working' | 'blocked' | 'done' | 'idle' | 'unknown' | 'error'

/** Additive (API_CONTRACT "Implementation notes"): `agent` = a coding agent runs in the terminal/pane,
 *  `pane` = any other open terminal/pane, so the tab is never empty while Herdr runs. */
export type HerdrRole = 'agent' | 'pane'
/** `hc` = herdr-core (herdr-app, current generation); `legacy` = the herdr 0.9.5 server. */
export type HerdrBackend = 'hc' | 'legacy'

export interface HerdrAgent {
  id: string
  name: string
  kind: string
  state: HerdrState
  workspace: string
  tab: string
  pane: string
  cwd: string
  last_output: string[]
  role?: HerdrRole
  backend?: HerdrBackend
  /** hc: the foreground program (hermes/claude/codex/bash…); `kind` normalises shells to "shell". */
  program?: string | null
  /** hc: raw OSC 7501 status (idle|working|done|blocked|error); null = the program reports none. */
  status?: string | null
  /** hc: live | finished (hc's own `state`; the contract's `state` is the status enum). */
  lifecycle?: 'live' | 'finished'
  /** hc: the herdr-app "space / tab" label. */
  where?: string | null
  parent?: string | null
  children?: string[]
  started_at?: string | null
  last_active_at?: string | null
  /** hc: the program's own status message (OSC 7501 `msg`, ≤ 200 chars), e.g. Hermes'
   *  "<description>: <command>" while an approval waits; null = none reported. */
  activity?: string | null
  /** hc: what a blocked program waits for (OSC 7501 `kind`); null unless blocked and reported.
   *  `permission` rows can be answered with POST /api/agents/{id}/approval. */
  blocked_kind?: HerdrBlockedKind | null
  /** The waiting approval in plain words; null or missing = unknown. */
  explain?: ApprovalExplain | null
  /** The answers the waiting approval offers; missing = the backend does not say. */
  choices?: Array<'once' | 'session' | 'always' | 'deny'>
}

export type HerdrBlockedKind = 'permission' | 'question' | 'auth' | (string & {})

export type HermesSessionSource = 'cli' | 'matrix' | 'cron' | 'kanban' | 'delegate' | (string & {})

export interface HermesSession {
  id: string
  title: string
  source: HermesSessionSource
  profile: string
  model: string
  started_at: string | null
  last_active_at: string | null
  active: boolean
  message_count: number
  cwd: string | null
}

export interface ClaudeCodeSession {
  id: string
  project_dir: string
  cwd: string | null
  started_at: string | null
  last_active_at: string | null
  first_prompt: string
  message_count: number
  running: boolean
}

export interface CodexSession {
  id: string
  cwd: string | null
  started_at: string | null
  last_active_at: string | null
  first_prompt: string
  message_count: number
  running: boolean
  model: string | null
}

/** agy's run status (`CASCADE_RUN_STATUS_*` lower-cased); `unknown` when the store has none. */
export type AntigravityStatus = 'idle' | 'running' | 'busy' | 'canceling' | 'unspecified' | 'unknown' | (string & {})

/** One agy conversation from ~/.gemini/antigravity-cli/conversation_summaries.db (API_CONTRACT "Antigravity"). */
export interface AntigravitySession {
  id: string
  /** The stored title, else the preview, else `<agent> (subagent)`, else "agy conversation" (≤ 200 chars). */
  title: string
  /** agy's own preview of the conversation (≤ 200 chars), null when empty. */
  preview: string | null
  cwd: string | null
  workspaces: string[]
  /** Always null: the summaries table has no creation time. */
  started_at: string | null
  last_active_at: string | null
  last_user_input_at: string | null
  step_count: number
  status: AntigravityStatus
  /** A live agy process runs it, or the store says running/busy within the last 10 minutes. */
  active: boolean
  killed: boolean
  /** Set for subagent conversations (with `parent_id` and `nesting_depth` ≥ 1). */
  agent_name: string | null
  parent_id: string | null
  nesting_depth: number
  project_id: string | null
}

export interface SourceBlock {
  available: boolean
  error?: string | null
}

export interface HerdrBackendState {
  available: boolean
  error?: string | null
}

export interface HerdrBlock extends SourceBlock {
  agents: HerdrAgent[]
  /** Additive (2027-01-01): unavailable because Herdr was never set up on this machine. Missing = it was. */
  never_set_up?: boolean
  /** Additive: the backend the rows come from first (`hc` when herdr-core answers, else `legacy`, null when both are down). */
  backend?: HerdrBackend | null
  backends?: Partial<Record<HerdrBackend, HerdrBackendState>>
}
export interface HermesBlock extends SourceBlock {
  sessions: HermesSession[]
}
export interface ClaudeCodeBlock extends SourceBlock {
  sessions: ClaudeCodeSession[]
}
export interface CodexBlock extends SourceBlock {
  sessions: CodexSession[]
}
export interface AntigravityBlock extends SourceBlock {
  sessions: AntigravitySession[]
}

export interface AgentsResponse {
  generated_at: string
  herdr: HerdrBlock
  hermes: HermesBlock
  claude_code: ClaudeCodeBlock
  codex: CodexBlock
  /** Additive (2026-11-18); the client fills an unavailable block in for older backends. */
  antigravity: AntigravityBlock
}

export type TranscriptRole = 'user' | 'assistant' | 'tool' | 'system'

export interface TranscriptEntry {
  role: TranscriptRole
  ts: string | null
  text: string
}

export type AgentItem = HerdrAgent | HermesSession | ClaudeCodeSession | CodexSession | AntigravitySession

export type AgentDetail = AgentItem & {
  transcript_tail: TranscriptEntry[]
}

// ----------------------------------------------------------------- board

export type TaskStatus =
  | 'todo'
  | 'ready'
  | 'running'
  | 'blocked'
  | 'review'
  | 'done'
  | 'scheduled'
  | 'triage'
  | 'archived'

export interface BoardTask {
  id: string
  board: string
  title: string
  status: TaskStatus
  assignee: string | null
  priority: number
  parents: string[]
  children: string[]
  updated_at: string | null
  summary: string | null
  /** A name to show; null when there is no usable one, absent on an older backend. Then show "Job for <assignee>"
   *  ("Unassigned job" without one). Never fall back to `title`: it can be the text the rule rejected. */
  plain_title?: string | null
  /** The Heartbeat project the card belongs to, whatever its board; null for none. Absent on an older backend. */
  project_slug?: string | null
  /** 'kanban', or 'dispatch' for a staff job. Absent on an older backend. */
  source?: string
  /** On a staff job that may no longer wait for anybody (board_jobs.py). Absent while it waits. */
  follow_up?: 'later_job' | 'merged' | 'closed_unreviewed' | 'unknown'
}

export interface BoardResponse {
  generated_at: string
  available: boolean
  error?: string | null
  // an unreadable board has tasks null and says why; a readable one has neither key
  boards: { slug: string; name: string; tasks?: null; reason?: string }[]
  tasks: BoardTask[]
  errors?: string[] // what could not be read; absent on an older backend
}

// ------------------------------------------------------------------ chat

export interface ChatRequest {
  message: string
  session_id?: string
}

export interface ChatResponse {
  reply: string
  session_id: string
}

/** One `progress` line of POST /api/chat/stream: a started tool (or an approval wait / status line). */
export interface ChatProgress {
  tool: string
  preview: string
}

// ---------------------------------------------------------------- events

export type EventName = 'agents' | 'board' | 'portfolio' | 'chat'

export interface EventPayload {
  ts: string
  reason: 'herdr' | 'poll' | (string & {})
}

// ------------------------------------------------------------------ usage
// GET /api/usage?days=N — API_CONTRACT "Usage" section. Costs are `null` where the store carries no
// pricing (Claude Code, Codex, Hermes rows with cost_status "unknown"); never invented client-side.

export type UsageStore = 'hermes' | 'claude_code' | 'codex'

export interface UsageTotals {
  tokens_in: number
  tokens_out: number
  cache_read: number
  cache_write: number
  reasoning: number
  api_calls: number
  estimated_cost_usd: number | null
  sessions: number
  /** Additive: in + out + cache_read + cache_write (same definition as `hermes insights`). */
  tokens_total: number
  /** Additive: sessions that contributed no cost estimate (unknown pricing). */
  sessions_without_cost: number
}

export interface UsageModelRow {
  model: string
  provider: string
  /** The store the rows come from, not the Hermes platform. */
  source: UsageStore | (string & {})
  sessions: number
  api_calls: number
  tokens_in: number
  tokens_out: number
  cache_read: number
  cache_write: number
  reasoning: number
  tokens_total: number
  estimated_cost_usd: number | null
  share_pct: number
}

export interface UsageDayRow {
  date: string
  model: string
  tokens_total: number
  estimated_cost_usd: number | null
  api_calls?: number
}

export interface UsageSourceRow {
  /** `hermes:<platform>` (cli, matrix, cron, subagent, local, …), `claude_code` or `codex`. */
  source: string
  store?: UsageStore | (string & {})
  sessions: number
  tokens_total: number
  estimated_cost_usd: number | null
  api_calls?: number
  share_pct?: number
}

export interface UsageProfileRow {
  profile: string
  sessions: number
  tokens_total: number
  estimated_cost_usd: number | null
  api_calls?: number
  share_pct?: number
}

export interface RateLimitWindow {
  name: string
  used_percent: number | null
  remaining_percent?: number | null
  window_minutes?: number | null
  resets_at: string | null
}

export interface RateLimitBlock {
  provider?: string | null
  weekly_pct_used: number | null
  resets_at: string | null
  windows: RateLimitWindow[]
  plan_type?: string | null
  stale?: boolean
  observed_at?: string | null
  band?: string | null
  most_constrained_remaining?: number | null
  source?: string | null
}

export interface RateLimits {
  available: boolean
  anthropic: RateLimitBlock | null
  codex: RateLimitBlock | null
  raw: unknown
  errors: Partial<Record<'anthropic' | 'codex', string | null>>
  /** Runtimes with no command on this machine and no reading: not found, not failing. */
  absent?: ('anthropic' | 'codex')[]
  /** Gauge order, the plan the person has first. */
  order?: ('anthropic' | 'codex')[]
}

/** One local day of agy activity: conversations last modified that day and their steps (no tokens). */
export interface UsageAntigravityDay {
  date: string
  sessions: number
  steps: number
}

/** Additive (2026-11-18): agy stores no token counts, so it gets sessions/steps per day outside the token tables. */
export interface UsageAntigravity {
  available: boolean
  error?: string | null
  totals: { sessions: number; steps: number }
  by_day: UsageAntigravityDay[]
}

export interface UsageResponse {
  generated_at: string
  window_days: number
  /** Additive: first/last local calendar day of the window (YYYY-MM-DD) and the zone used for bucketing. */
  window_start?: string
  window_end?: string
  timezone?: string
  /** `antigravity` is additive: agy's conversation_summaries.db exists. */
  stores: Record<UsageStore, boolean> & { antigravity?: boolean }
  /** Additive: stores that could not be read, wholly or in part, so the totals are incomplete. */
  unread?: string[]
  totals: UsageTotals
  by_model: UsageModelRow[]
  by_day: UsageDayRow[]
  by_source: UsageSourceRow[]
  by_profile: UsageProfileRow[]
  rate_limits: RateLimits
  /** null when the backend predates agy support. */
  antigravity?: UsageAntigravity | null
}

// ------------------------------------------------------------------ lanes
// GET /api/lanes, GET /api/lanes/{key}, POST /api/lanes/{key}/resume: each Heartbeat lane joined to its
// Herdr space and live terminals, its hermes-bag checkpoint, open kanban cards and open dispatch jobs.

/** `main` = the project's own lane (lane == slug); `side` = a checkpoint named `<slug>-…`; `unattached` = any other checkpoint. */
export type LaneKind = 'main' | 'side' | 'unattached'

/** Rollup over the lane's terminals: blocked > error > working > idle > done > shell (no agent status) > none (no terminals). */
export type LaneState = 'blocked' | 'error' | 'working' | 'idle' | 'done' | 'shell' | 'none'

/** How the Herdr space was tied to the lane: an operator pin, or the name matcher's score. */
export type LaneSpaceMatch = 'pinned' | 'exact' | 'prefix' | 'tokens' | (string & {})

export interface LaneSpace {
  /** null when herdr-app was down and the space was rebuilt from hc's terminals. */
  id: string | null
  name: string
  match: LaneSpaceMatch
  /** Set for a tab-scoped side lane: the tab named after it. */
  tab: { id: string | null; name: string } | null
}

export interface LaneTerminal {
  address: string
  tab: string | null
  tab_id: string | null
  /** null = a plain shell; otherwise the agent running there (hermes, …). */
  app: string | null
  /** The terminal's status: idle | working | done | blocked | error, or null when none is reported. */
  state: string | null
  name: string | null
}

export interface LaneCheckpoint {
  path: string
  created_at: string | null
  age_hours: number | null
  active_task: string | null
  next_step: string | null
  blockers: string[]
}

/** An open kanban card attached to the lane's project (board task fields). */
export interface LaneCard {
  id: string
  title: string
  status: string
  board?: string
  assignee?: string | null
  priority?: number | null
  project_slug?: string | null
  updated_at?: string | null
}

/** An open orchestrator dispatch job (its meta.json). */
export interface LaneJob {
  name: string
  runtime?: string | null
  mode?: string | null
  cwd?: string | null
  project?: string | null
  lane?: string | null
  address?: string | null
  started_at?: string | null
  closed_at?: string | null
}

/** What resume would do now; `action` null = it would refuse (the hint says why). */
export type LaneResumeAction = 'show' | 'open_tab' | 'create_space'

export interface LaneResumePreview {
  action: LaneResumeAction | null
  terminal: string | null
  hint: string
}

export interface Lane {
  lane: string
  project: string | null
  name: string
  kind: LaneKind
  priority: number | null
  status: ProjectStatus | (string & {}) | null
  home: string | null
  superseded: boolean
  /** A main lane with no space, no checkpoint, no open cards and no open jobs. */
  quiet: boolean
  space: LaneSpace | null
  other_spaces: { id: string | null; name: string }[]
  terminals: LaneTerminal[]
  state: LaneState
  checkpoint: LaneCheckpoint | null
  cards: LaneCard[]
  jobs: LaneJob[]
  resume: LaneResumePreview
}

/** A Herdr space no lane claimed; `candidates` lists the lanes it tied between (ambiguous), else []. */
export interface UnmatchedSpace {
  id: string | null
  name: string
  terminals: LaneTerminal[]
  candidates: string[]
}

export interface LanesAvailable {
  portfolio: boolean
  checkpoints: boolean
  herdr_app: boolean
  board: boolean
  dispatch: boolean
}

export interface LanesResponse {
  generated_at: string
  available: LanesAvailable
  /** One plain note per source problem (`herdr-app: <reason>`, a stale pin…); the payload is still served. */
  errors: string[]
  /** Main lanes by priority, each followed by its side lanes; then unattached lanes (newest first). */
  lanes: Lane[]
  spaces_unmatched: UnmatchedSpace[]
}

export interface LaneResponse {
  generated_at: string
  lane: Lane
}

export interface LaneResumeRequest {
  /** Start a new Hermes session even when an agent already runs in the lane (default false). */
  new?: boolean
  /** Show the new tab in the Herdr window (default true). */
  focus?: boolean
}

/** `found` = focus false and the lane already had an agent: nothing ran, `terminal` names it. */
export type LaneResultAction = 'shown' | 'found' | 'opened_tab' | 'created_space' | 'pinned' | 'unpinned'
export type LaneResultReason = 'not_found' | 'ambiguous' | 'refused' | 'unavailable' | 'error' | 'usage'

/** scripts/lanes.py's result object: the body of every POST /api/lanes/{key}/resume answer, errors included. */
export interface LaneResumeResult {
  ok: boolean
  lane: string | null
  project: string | null
  action: LaneResultAction | (string & {}) | null
  space_id: string | null
  tab_id: string | null
  terminal: string | null
  /** The first message the new Hermes session was seeded with. */
  sent: string | null
  /** One plain line for a person. */
  message: string
  dry_run: boolean
  argv: string[] | null
  error: string | null
  reason: LaneResultReason | (string & {}) | null
  candidates: string[]
}

// ------------------------------------------------------------------ office
// GET /api/office, POST /api/office/staff/{slug}/fire|pause|resume, POST /api/office/jobs/{name}/review
// (API_CONTRACT "GET /api/office", added 2026-12-26): the operator's company as an office, its rooms, its staff and
// what each person is doing. The backend only reads; the actions run scripts/company.py.
// Every door (added 2026-12-26, additive): the Chief of Staff's `conversations`, the visitors' `started_by` / room
// fields and POST /api/office/show/{terminal} ("Show in Herdr", scripts/lanes.py focus).
// Name your business (added 2026-12-26, additive): POST /api/office/company {name} starts the company,
// POST /api/office/company/rename {name} renames it (both run scripts/company.py).

export type OfficeRoomKind = 'office' | 'boardroom' | 'department' | 'breakroom' | (string & {})

export interface OfficeRoom {
  id: string
  name: string
  kind: OfficeRoomKind
  description: string
  /** The head's staff slug; null when the head's seat is vacant (or the room has no head). */
  head: string | null
  head_seat: string | null
  /** Project slugs the room looks after. */
  projects: string[]
  /** The room works for the whole company (Security, Knowledge, the Board, the CEO's office). */
  serves_all: boolean
}

export type StaffTier = 'board' | 'management' | 'middle' | 'employee'

/** `paused` while the CEO has them paused; else the open job's state (`done` = finished and not yet closed); else `idle`. */
/** `unknown`: Master Control's tick cannot be read, or its run looks dead, or the job's exit file cannot be read. */
export type StaffStatus = 'working' | 'blocked' | 'done' | 'error' | 'idle' | 'paused' | 'unknown'

export type OfficeJobState = 'working' | 'blocked' | 'done' | 'error' | 'idle' | 'unknown'

/** The person's newest open dispatch job. */
export interface OfficeJob {
  name: string
  /** claude | codex | agy | hermes | worker-a … */
  runtime: string
  /** ask (read-only) | edit | session */
  mode: string | null
  project: string | null
  lane: string | null
  /** The first line of the task, at most 200 characters. */
  task: string | null
  started_at: string | null
  finished_at: string | null
  state: OfficeJobState | (string & {})
  /** The job's live herdr row (GET /api/agents/herdr/{agent_id}), when there is one. */
  agent_id: string | null
  terminal: string | null
  /** The review chain (company.py); missing from older backends. */
  stage?: ReviewStage | (string & {})
  reviewer?: string | null
  /** Who acts next, by name; null once sent back or escalated. */
  waiting_on?: string | null
}

export type ReviewStage = 'awaiting_lead' | 'awaiting_avery' | 'sent_back' | 'escalated' | 'closed'

/** A job a reviewer escalated to the CEO: the only reviews on his list. */
export interface NeedsYouItem {
  job: string
  slug: string
  name: string
  by: string
  by_name: string
  reason: string
  at: string
  task: string
  project: string | null
}

/** A blocked job's pending prompt; answer it with POST /api/agents/{terminal}/approval. */
export interface OfficeApproval {
  terminal: string
  kind: HerdrBlockedKind | null
  description: string | null
  command: string | null
  /** Why the Chief of Staff left this prompt to the CEO (scripts/staff_approvals.py); missing when she has not. */
  escalation?: string
  explain?: ApprovalExplain | null
  choices?: Array<'once' | 'session' | 'always' | 'deny'>
}

/** D6: informs the CEO, nothing acts on it. Rates are null until there is something to divide. */
export interface Scorecard {
  jobs_started: number
  jobs_finished: number
  /** He judges after this many finished jobs. */
  judge_after: number
  reviewed: number
  accepted_first_pass: number
  first_pass_rate: number | null
  rework: number
  blocked: number
  blocked_rate: number | null
  median_cycle_minutes: number | null
  /** Always null for now: per-job tokens are not measured yet. */
  tokens_per_accepted: number | null
  overrides: number
}

export interface StaffMember {
  slug: string
  name: string
  title: string
  tier: StaffTier
  /** The room id. */
  room: string
  seat: string
  /** null: reports to the CEO (board members advise the CEO). */
  reports_to_seat: string | null
  /** The manager's staff slug, null when the CEO or a vacant seat. */
  reports_to: string | null
  /** Display text: "CEO", "Morgan Hale, Software Lead" or "Software Lead (vacant)". */
  manager_label: string
  /** `profile` = the orchestrator profile itself (the Chief of Staff); `catalog` = a persona file. */
  agent_kind: 'catalog' | 'profile' | (string & {})
  agent_file: string
  model: string | null
  /** YYYY-MM-DD */
  hired_at: string | null
  status: StaffStatus
  activity: string | null
  job: OfficeJob | null
  approval: OfficeApproval | null
  scorecard: Scorecard
  /** The Chief of Staff's conversations (every other person: empty; missing from older backends). */
  conversations?: OfficeConversation[]
}

/**
 * One conversation of the Chief of Staff: an active Console chat run (`chat`), or a Hermes pane the CEO opened in
 * Herdr (`herdr`), placed in a room through the Lanes join (its space's lane gives the project, the project the room).
 */
export interface OfficeConversation {
  kind: 'chat' | 'herdr' | (string & {})
  /** "Console chat" or "Hermes in <space> / <tab>". */
  label: string
  /** working | blocked (waiting for the CEO) | idle | done | error | unknown */
  state: string
  activity: string | null
  blocked_kind: HerdrBlockedKind | null
  /** The pane's terminal (POST /api/office/show/{terminal}); null for a chat. */
  terminal: string | null
  run_id: string | null
  session_id: string | null
  project: string | null
  /** The room id whose projects hold `project`; null when unknown. */
  room: string | null
  space: string | null
  tab: string | null
}

export interface Vacancy {
  seat: string
  title: string
  tier: StaffTier
  room: string
  reports_to_seat: string | null
  /** Persona files on the bench that could fill the seat. */
  candidates: string[]
}

export interface Alumnus {
  slug: string
  name: string
  title: string
  seat: string
  agent_file: string
  left_at: string | null
  reason: string | null
}

/** A live agent no staff job explains: a herdr row, a running Claude Code or Codex session, an active Hermes session. */
export interface Visitor {
  id: string
  source: string
  label: string
  state: string
  activity: string | null
  blocked_kind: HerdrBlockedKind | null
  terminal: string | null
  /** The app Herdr reports (hermes, claude, codex, agy …). The fields below are missing from older backends. */
  app?: string | null
  /** `you`: the CEO opened it; `chief_of_staff`: a dispatch job; `agent`: another agent started it. */
  started_by?: 'you' | 'chief_of_staff' | 'agent' | (string & {}) | null
  project?: string | null
  /** The room its project belongs to; null: the lobby. */
  room?: string | null
  space?: string | null
  tab?: string | null
  /** The Chief of Staff's slug when this is one of her Hermes panes (drawn on her card, not on the floor). */
  conversation_of?: string | null
}

export interface OfficeEvent {
  at: string
  text: string
  slug: string | null
}

export interface OfficeCompany {
  name: string
  ceo: string
  motto: string | null
}

export interface Office {
  /** false: no company/org.json yet; every list is empty and `setup_hint` says how to start a company. */
  configured: boolean
  generated_at: string
  setup_hint?: string | null
  /** Not configured: true when a company can be started here (false: a roster exists but cannot be read). */
  can_start?: boolean
  /** The Chief of Staff's slug (the chief-of-staff seat, else the orchestrator profile's holder). */
  chief_of_staff?: string | null
  company: OfficeCompany | null
  rules: { judge_after: number; done_hours: number }
  rooms: OfficeRoom[]
  staff: StaffMember[]
  vacancies: Vacancy[]
  alumni: Alumnus[]
  visitors: Visitor[]
  /** Newest first. */
  events: OfficeEvent[]
  /** Escalated jobs waiting for the CEO, oldest first. null: could not be checked; only [] means nothing. */
  needs_you: NeedsYouItem[] | null
  /** Sources not read in full; a list that comes with one may be incomplete. */
  unread: string[]
  /** true: the CEO has to be asked whether anything was recorded before; the ledger is missing or empty. */
  record_missing: boolean
}

export type StaffAction = 'fire' | 'pause' | 'resume' | 'review'
export type StaffActionReason = 'usage' | 'unknown' | 'conflict' | 'script_error' | 'timeout' | (string & {})

/** The body of every staff action answer, errors included (400 usage, 404 unknown, 409 conflict, 502, 504). */
export interface StaffActionResult {
  ok: boolean
  /** The employee (for a review: whose job it was). */
  slug: string | null
  action: StaffAction | (string & {}) | null
  /** One plain line for a person. */
  message: string
  error: string | null
  reason: StaffActionReason | null
}

export interface FireRequest {
  /** 1 to 500 characters. */
  reason: string
  /** Close their running jobs now instead of letting them finish. */
  stop_live?: boolean
}

export interface PauseRequest {
  note?: string
}

/** POST /api/office/show/{terminal}: scripts/lanes.py focus's result (errors too: 400, 404, 502, 503, 504). */
export interface ShowInHerdrResult {
  ok: boolean
  terminal: string | null
  /** `shown` when it worked. */
  action: string | null
  /** One plain line for a person. */
  message: string
  error: string | null
  reason: string | null
  space_id?: string | null
  tab_id?: string | null
}

/** POST /api/office/company and POST /api/office/company/rename: `{name}`, 1 to 60 characters. */
export interface CompanyNameRequest {
  name: string
}

/** The answer of starting or renaming the company (errors too: 400 usage, 409 conflict, 502, 504). */
export interface CompanyActionResult {
  ok: boolean
  action: 'start' | 'rename' | (string & {}) | null
  /** One plain line for a person. */
  message: string
  error: string | null
  reason: string | null
  /** The company's name after the change. */
  name?: string | null
  /** Rename: the name before. */
  old_name?: string | null
}

/** The contract also has `override` (he overruled the employee); the Office view offers accept and rework only. */
export type ReviewVerdict = 'accept' | 'rework' | 'override'

export interface ReviewRequest {
  verdict: ReviewVerdict
  note?: string
}

// ------------------------------------------------------------ chat runs and history
// API_CONTRACT "Chat runs and history (added 2026-11-19)": each turn runs on the Console's run hub (POST /api/chat/runs,
// GET /api/chat/runs/{id}/events); the chats are the orchestrator's own `console-` sessions (GET /api/chat/sessions).

/** `tool` = a tool call, `subagent` = a helper it started, `note` = its mid-turn commentary. */
export type ChatStepKind = 'tool' | 'subagent' | 'note' | (string & {})
export type ChatStepStatus = 'running' | 'ok' | 'error' | (string & {})

/** One thing the orchestrator did in a turn. Times are epoch seconds. */
export interface ChatStep {
  /** A tool's Hermes `tool_call_id`; `subagent-<child session id | Console seq>` for a helper. */
  id: string
  /** The Console seq of the event that last changed it. */
  seq: number
  kind: ChatStepKind
  /** The tool name (`terminal`, `read_file`, …); the contract leaves it open for helpers and notes. */
  tool: string | null
  /** One line, at most 200 chars (a note's text: at most 300). */
  label: string
  status: ChatStepStatus
  started_at: number | null
  ended_at: number | null
  /** Null while running. */
  duration_s: number | null
  /** At most 500 chars, or null. */
  result: string | null
}

/** Active: starting | running | waiting_for_approval | stopping. Finished: completed | failed | cancelled | interrupted | lost. */
export type ChatRunStatus =
  | 'starting'
  | 'running'
  | 'waiting_for_approval'
  | 'stopping'
  | 'completed'
  | 'failed'
  | 'cancelled'
  | 'interrupted'
  | 'lost'
  | (string & {})

/** A turn the hub knows. */
export interface ChatRun {
  run_id: string
  session_id: string
  status: ChatRunStatus
  active: boolean
  /** The operator's message, at most 200 chars. */
  message: string
  started_at: number
  ended_at: number | null
  /** `<tool>: <label>` of the newest running step, else null (at most 160 chars). */
  current: string | null
  step_count: number
  error: string | null
}

/** A pending approval as a run carries it: POST /api/chat/stream's `approval` event (plus `seq` on the run stream). */
export interface ChatRunApproval {
  run_id: string
  command: string
  description: string
  choices: Array<'once' | 'session' | 'always' | 'deny'>
  pattern_key: string | null
  request_id: string | null
  execution_generation: number | null
  timeout_s: number | null
  /** The approval in plain words; null or missing = unknown. */
  explain?: ApprovalExplain | null
}

export interface ChatRunDetail extends ChatRun {
  steps: ChatStep[]
  reply: string | null
  /** The pending approval while `waiting_for_approval`, else null. */
  approval: ChatRunApproval | null
  /** The newest event seq (-1 before any event): stream with `?after=last_seq`. */
  last_seq: number
}

/** One chat. */
export interface ChatSession {
  id: string
  /** Hermes' title, else the first user message (at most 80 chars), else `New chat`. */
  title: string
  started_at: number | null
  message_count: number
  tool_call_count: number
  active_run_id: string | null
}

/** Each user message, and each turn's final assistant reply. */
export interface ChatMessage {
  role: 'user' | 'assistant'
  text: string
  at: number | null
}

/** One per user message, with its steps rebuilt from the transcript. */
export interface ChatTurn {
  index: number
  user: string
  at: number | null
  steps: ChatStep[]
}

export interface ChatSessionDetail {
  session: ChatSession
  messages: ChatMessage[]
  turns: ChatTurn[]
}

/** The terminal event of a run's stream. `reply` is null unless the run completed. */
export interface ChatRunDone {
  seq: number
  run_id: string
  session_id: string
  status: ChatRunStatus
  reply: string | null
  error: string | null
  usage: unknown
}

/** One event of GET /api/chat/runs/{id}/events: the SSE event name plus its data, as on the wire. */
export type ChatRunEvent =
  | ({ event: 'step' } & ChatStep)
  | { event: 'status'; seq: number; status: ChatRunStatus; note: string | null }
  | ({ event: 'approval'; seq: number } & ChatRunApproval)
  | ({ event: 'done' } & ChatRunDone)

// ---------------------------------------------------------------- chat auto-check (added 2026-11-19)
// docs/plans/2026-11-19-chat-auto-check.md: the project a chat is about, and each lane terminal's Herdr status line.
// The two interfaces below merge into ChatSessionDetail and LaneTerminal above; their fields are optional because a
// Console backend from before 2026-11-19 does not send them.

/** The project lane a chat is about: its title, then its first user message, matched on lane names like Lanes does. */
export interface ChatSubject {
  lane: string
  project: string
  name: string
  /** Which text decided. */
  matched: 'title' | 'message'
}

export interface ChatSessionDetail {
  /** null: the chat names no one project. */
  subject?: ChatSubject | null
}

export interface LaneTerminal {
  /** The agent's own status line (at most 200 characters) from the Herdr source, joined by address; else null. */
  activity?: string | null
  /** When the Herdr source last saw the terminal active (ISO time); null when it does not list the terminal. */
  last_active_at?: string | null
}
