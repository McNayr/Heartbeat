/**
 * Plain names for what the orchestrator does (shared by the Chat bubble, the working bar and Activity): the tool's
 * everyday name, while the step's label keeps the real command, path or query.
 */
import type { ChatStep } from '../../api/types'

const NAMES: Record<string, string> = {
  terminal: 'Command',
  read_file: 'Read file',
  write_file: 'Write file',
  patch: 'Edit file',
  search_files: 'Search files',
  web_search: 'Web search',
  web_extract: 'Read web page',
  delegate_task: 'Helpers',
  skill_view: 'Skill',
  execute_code: 'Script',
  clarify: 'Question',
  memory: 'Memory',
}

/** terminal → Command, read_file → Read file, browser_* → Browser, …; any other tool keeps its name. */
export function plainToolName(tool: string | null | undefined): string {
  if (!tool) return 'Step'
  if (tool.startsWith('browser_')) return 'Browser'
  return NAMES[tool] ?? tool
}

/** A step's plain name: its tool's, `Helper` for a helper it started, `Note` for its commentary. */
export function stepName(step: Pick<ChatStep, 'kind' | 'tool'>): string {
  if (step.kind === 'subagent') return 'Helper'
  if (step.kind === 'note') return 'Note'
  return plainToolName(step.tool)
}

/** "Command: hc read t31" — what the working bar says the orchestrator is doing. */
export function stepSummary(step: Pick<ChatStep, 'kind' | 'tool' | 'label'>): string {
  const name = stepName(step)
  return step.label ? `${name}: ${step.label}` : name
}

/** 0.124 → "0.1 s", 12.4 → "12 s", 75 → "1 min 15 s"; null (still running) → "". */
export function formatDuration(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds) || seconds < 0) return ''
  if (seconds < 10) return `${(Math.round(seconds * 10) / 10).toFixed(1)} s`
  if (seconds < 60) return `${Math.round(seconds)} s`
  const whole = Math.round(seconds)
  return `${Math.floor(whole / 60)} min ${whole % 60} s`
}

const pad = (n: number) => String(n).padStart(2, '0')

/** Epoch seconds → local HH:MM:SS (24 h); "" when unknown. */
export function clockOf(epochSeconds: number | null | undefined): string {
  if (epochSeconds == null || !Number.isFinite(epochSeconds)) return ''
  const d = new Date(epochSeconds * 1000)
  return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`
}
