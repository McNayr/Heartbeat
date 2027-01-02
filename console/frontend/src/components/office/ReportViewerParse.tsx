/**
 * The heartbeat-message block that ends a staff report, read in the browser so the report viewer can show it as a
 * header. A port of `parse` in scripts/staff_message.py, which stays the authority: the same fences, the same rules,
 * and nothing is guessed from a broken block. ReportViewer.test.tsx holds both to the same sample file.
 * A message is the sender's own claim; showing it approves nothing.
 */

const LABEL = 'heartbeat-message'
const KINDS = ['blocked', 'approval', 'decision', 'fyi'] as const
// Other names people really use, and what they are read as. A Map, so that 'constructor' is not found in it.
const KIND_ALIASES = new Map([['review', 'fyi'], ['report', 'fyi']])
const STATUSES =['done', 'partial', 'failed'] as const
const RISK_CLASSES = ['R0', 'R1', 'R2', 'R3', 'R4'] as const
const HEADLINE_MAX = 120
const TEXT_FIELDS = ['want', 'why', 'if_nothing', 'recommended', 'undo', 'log_line', 'doc_notes'] as const
const LIST_FIELDS = ['evidence', 'not_verified'] as const
const OPTION_FIELDS = ['id', 'label', 'effect']
const REQUIRED = ['kind', 'status', 'headline', 'risk_class']
const FIELDS: string[] = [...REQUIRED, ...TEXT_FIELDS, ...LIST_FIELDS, 'needs', 'options']
// What Python's str.strip() removes, so `needs` is blank here when it is blank there. trim() differs: it keeps
// \x1c-\x1f and \x85, and removes \ufeff.
// eslint-disable-next-line no-control-regex
const NEEDS_BLANK = /^[\t-\r\x1c- \x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]*$/
// eslint-disable-next-line no-control-regex
const HEADLINE_BAD = /[\x00-\x1f\x7f-\x9f\u2028\u2029]/
const FENCE = /^ {0,3}(`{3,}|~{3,})(.*)$/

export interface StaffOption {
  id: string
  label: string
  effect: string
}

export interface StaffMessage {
  kind: (typeof KINDS)[number]
  status: (typeof STATUSES)[number]
  headline: string
  risk_class: (typeof RISK_CLASSES)[number]
  want: string | null
  why: string | null
  /** Reads "not stated" when the sender left it out. */
  if_nothing: string
  recommended: string | null
  undo: string | null
  log_line: string | null
  doc_notes: string | null
  evidence: string[]
  /** Who the work goes to next, as the sender says. Empty when they named nobody. */
  needs: string[]
  /** null: the sender did not say. An empty list says everything was checked. */
  not_verified: string[] | null
  options: StaffOption[]
}

export type ParsedReport =
  | {
      state: 'sorted'
      message: StaffMessage
      /** The word the sender really wrote in `kind`. */
      sentKind: string
      /** The report without the block. */
      body: string
    }
  | { state: 'unsorted'; reason: string }

interface Block {
  text: string
  /** First and last line of the fenced block in the report. */
  from: number
  to: number
}

/** A block quoted inside another code fence is that fence's text, not a message. */
function findBlocks(lines: string[]): { blocks: Block[]; problem: string | null } {
  const blocks: Block[] = []
  let open: { marks: string; label: string; from: number } | null = null
  lines.forEach((line, i) => {
    const [, marks = '', info = ''] = FENCE.exec(line) ?? []
    if (!open) {
      if (marks && !(marks.startsWith('`') && info.includes('`'))) open = { marks, label: info.trim().split(/\s+/)[0] ?? '', from: i }
    } else if (marks && marks[0] === open.marks[0] && marks.length >= open.marks.length && !info.trim()) {
      if (open.label === LABEL) blocks.push({ text: lines.slice(open.from + 1, i).join('\n'), from: open.from, to: i })
      open = null
    }
  })
  // `open` is assigned inside the callback, which the compiler does not follow.
  const left = open as { label: string } | null
  if (!left) return { blocks, problem: null }
  return { blocks, problem: left.label === LABEL ? `the ${LABEL} block is never closed` : 'a code block is never closed, so what follows it cannot be read' }
}

/** The first key written twice in one object of valid JSON: JSON.parse would keep the last one without a word. */
function repeatedKey(json: string): string | null {
  const tokens = json.match(/"(?:[^"\\]|\\.)*"|[{}[\]:,]/g) ?? []
  const open: Array<Set<string> | null> = []
  for (const [i, token] of tokens.entries()) {
    if (token === '{') open.push(new Set())
    else if (token === '[') open.push(null)
    else if (token === '}' || token === ']') open.pop()
    else if (token.startsWith('"') && tokens[i + 1] === ':') {
      const key = JSON.parse(token) as string
      const keys = open.at(-1)
      if (keys?.has(key)) return key
      keys?.add(key)
    }
  }
  return null
}

const isText = (v: unknown): v is string => typeof v === 'string' && v.trim() !== ''
const isBlank = (v: unknown) => v == null || (typeof v === 'string' && v.trim() === '')
const isObject = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v)
const isName = (v: unknown): v is string => typeof v === 'string' && !NEEDS_BLANK.test(v)
const shown = (v: unknown) => (typeof v === 'string' ? `'${v}'`.slice(0, 60) : Array.isArray(v) ? 'a list' : v === null ? 'null' : typeof v)

/** The kind a sent word is read as, or null when it is refused. Letters only: a Kelvin sign lowercases to k. */
function readKind(sent: unknown): StaffMessage['kind'] | null {
  if (typeof sent !== 'string' || !/^[A-Za-z]+$/.test(sent)) return null
  const word = sent.toLowerCase()
  const read = KIND_ALIASES.get(word) ?? word
  return KINDS.find((k) => k === read) ?? null
}

function optionProblems(data: Record<string, unknown>, kind: StaffMessage['kind'] | null): string[] {
  const options = data.options ?? []
  const wellFormed = (o: unknown) => isObject(o) && Object.keys(o).length === OPTION_FIELDS.length && OPTION_FIELDS.every((k) => isText(o[k]))
  if (!Array.isArray(options) || !options.every(wellFormed)) return ['options must be a list of {id, label, effect}, each a text']
  const problems: string[] = []
  const ids = (options as StaffOption[]).map((o) => o.id)
  if (new Set(ids).size !== ids.length) problems.push('two options share an id')
  if (isText(data.recommended) && !ids.includes(data.recommended)) problems.push(`recommended is ${shown(data.recommended)}, which is not an option's id`)
  if (kind === 'decision') {
    if (options.length < 2) problems.push('decision messages need at least two options')
    if (isBlank(data.recommended)) problems.push('recommended is missing: decision messages need it')
  }
  return problems
}

function validate(data: unknown): string[] {
  if (!isObject(data)) return ['the block must hold one JSON object']
  const problems = Object.keys(data)
    .filter((k) => !FIELDS.includes(k))
    .map((k) => `unknown field ${shown(k)}`)
  problems.push(...REQUIRED.filter((k) => !(k in data)).map((k) => `${k} is missing`))
  const kind = readKind(data.kind)
  if ('kind' in data && kind === null) problems.push(`kind is ${shown(data.kind)}, not one of ${KINDS.join(', ')}`)
  for (const [key, allowed] of [['status', STATUSES], ['risk_class', RISK_CLASSES]] as const) {
    if (key in data && !(allowed as readonly unknown[]).includes(data[key])) problems.push(`${key} is ${shown(data[key])}, not one of ${allowed.join(', ')}`)
  }
  if ('headline' in data) {
    const headline = data.headline
    if (!isText(headline)) problems.push('headline must be text')
    else {
      const length = [...headline].length
      if (length > HEADLINE_MAX) problems.push(`headline is ${length} characters, at most ${HEADLINE_MAX}`)
      if (HEADLINE_BAD.test(headline)) problems.push('headline must be one line')
    }
  }
  for (const key of TEXT_FIELDS) if (data[key] != null && typeof data[key] !== 'string') problems.push(`${key} must be text`)
  for (const key of LIST_FIELDS) {
    const v = data[key]
    if (key === 'not_verified' && isName(v)) continue
    if (v != null && !(Array.isArray(v) && v.every(isText))) problems.push(`${key} must be a list of texts`)
  }
  const needs = data.needs
  if (!(needs == null || typeof needs === 'string' || (Array.isArray(needs) && needs.every(isName)))) problems.push('needs must be a text or a list of texts')
  problems.push(...optionProblems(data, kind))
  if (kind === 'blocked' || kind === 'approval' || kind === 'decision') {
    problems.push(...['want', 'why'].filter((k) => isBlank(data[k])).map((k) => `${k} is missing: ${kind} messages need it`))
  }
  if (kind === 'blocked' && data.status === 'done') problems.push('a blocked message cannot have status done')
  return problems
}

export function parseStaffReport(report: string | null): ParsedReport {
  const unsorted = (reason: string): ParsedReport => ({ state: 'unsorted', reason })
  if (!report?.trim()) return unsorted('the report is empty')
  const lines = report.split(/\r\n|\n|\r/)
  const { blocks, problem } = findBlocks(lines)
  if (problem) return unsorted(problem)
  const [block] = blocks
  if (!block) return unsorted(`the report has no ${LABEL} block`)
  if (blocks.length > 1) return unsorted(`the report has ${blocks.length} ${LABEL} blocks, not one`)

  let data: unknown
  let broken = false // half an emoji (\ud83d): with the u flag a whole pair is one code point and does not match
  const lone = /\p{Surrogate}/u
  try {
    data = JSON.parse(block.text, (key, value: unknown) => {
      if (lone.test(key) || (typeof value === 'string' && lone.test(value))) broken = true
      return value
    })
  } catch (e) {
    return unsorted(e instanceof RangeError ? `the ${LABEL} block is nested too deeply` : `the ${LABEL} block is not JSON (${(e as Error).message})`)
  }
  if (broken) return unsorted(`the ${LABEL} block holds characters that are not valid text`)
  const twice = repeatedKey(block.text)
  if (twice !== null) return unsorted(`the ${LABEL} block is not usable JSON: '${twice}' appears twice in one object`)
  const problems = validate(data)
  if (problems.length) return unsorted(problems.join('; '))

  const d = data as Record<string, unknown>
  const text = (k: string) => (isText(d[k]) ? (d[k] as string) : null)
  const needs = isName(d.needs) ? [d.needs] : Array.isArray(d.needs) ? (d.needs as string[]) : []
  const message: StaffMessage = {
    kind: readKind(d.kind) as StaffMessage['kind'],
    status: d.status as StaffMessage['status'],
    headline: d.headline as string,
    risk_class: d.risk_class as StaffMessage['risk_class'],
    want: text('want'),
    why: text('why'),
    if_nothing: text('if_nothing') ?? 'not stated',
    recommended: text('recommended'),
    undo: text('undo'),
    log_line: text('log_line'),
    doc_notes: text('doc_notes'),
    evidence: (d.evidence ?? []) as string[],
    needs,
    not_verified: isName(d.not_verified) ? [d.not_verified] : ((d.not_verified ?? null) as string[] | null),
    options: (d.options ?? []) as StaffOption[],
  }
  return { state: 'sorted', message, sentKind: d.kind as string, body: [...lines.slice(0, block.from), ...lines.slice(block.to + 1)].join('\n') }
}
