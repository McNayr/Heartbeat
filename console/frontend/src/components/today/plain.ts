/**
 * What may be printed on Today: short plain words. Anything that looks like a prompt, a path, a branch, a commit,
 * a job id or a test count is refused, and the caller says something plain instead.
 */
/** A slash beside one of these is a path or a branch, not "light/dark". */
const DIRS = new Set(
  'api app assets backend bin bug bugfix build chat chore company components config data dev dist docs etc feat feature fix fixtures frontend hermes home hooks hotfix integrations jobs lib logs main master next node_modules origin pages plans projects public refs release research scripts spike src static styles tests test tmp ui upstream usr utils var views'.split(
    ' ',
  ),
)

/** Swaps ordinary writing that looks technical (dates, "24/7", "light/dark", "Node.js") for a plain word before the check. */
const ordinary = (text: string) =>
  text
    .replace(/(?<![\w./-])\d{4}-\d{2}-\d{2}(?![\w/-])/g, 'date')
    .replace(/\b(?:Node|Next|Vue|Three|D3|Chart)\.js\b/g, 'name')
    .replace(/(?<![\w./-])\d{1,2}\/\d{1,2}(?![\w/-]|\.\w)/g, 'number')
    .replace(/(?<![\w./-])([A-Za-z]+)\/([A-Za-z]+)(?![\w/-]|\.\w)/g, (pair: string, a: string, b: string) => (DIRS.has(a.toLowerCase()) || DIRS.has(b.toLowerCase()) ? pair : 'words'))
    .replace(/(?<![\w-])(?:first|real|one|two|multi|self|non)-[a-z]+-[a-z]+(?![\w-])/gi, 'word')

const TECHNICAL: RegExp[] = [
  /[\n\r\\`{}<>|=]/,
  /^\s*[#>*-]/,
  /^\s*(you are|you're an?\b|you:|task:|worktree:)/i,
  /[\w.-]*\/[\w.-]+/, // a path or a branch
  /\b[\w-]+\.(tsx?|jsx?|py|md|json|jsonl|sh|css|html|toml|ya?ml|log|txt)\b/i,
  /\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b/i, // a commit
  /\b\w+_\w+\b/,
  /\b[a-z0-9]+(-[a-z0-9]+)+-(?=[a-f]*\d)[0-9a-f]{4}\b/i, // a job id with its suffix
  /\b(?![a-z0-9]+-(?:to|of|by|the|and|a)-)[a-z0-9]+(-[a-z0-9]+){2,}\b/, // a job name
  /^(?![a-z]+-(?:up|ups|in|out|off|on)$)[a-z0-9]+(-[a-z0-9]+)+$/, // a lone hyphenated name, but not "follow-up"
  /\b(backend|frontend|vitest|pytest)\s+(\d+|ok)\b/i,
  /\btsc\b/i,
  /\b\d+\s+(tests?|(passed|passing|failed|failures)(?!\s+(jobs?|runs?)\b))\b/i, // a count, but not "3 failed jobs"
]

/** A title: checked whole, then cut at a word when it is long. */
export function plainTitle(text: string, max = 70): string | null {
  const t = text.trim()
  const checked = ordinary(t)
  if (!t || TECHNICAL.some((pattern) => pattern.test(checked))) return null
  if (t.length <= max) return t
  const cut = t.slice(0, max)
  const space = cut.lastIndexOf(' ')
  return `${cut.slice(0, space > 0 ? space : max - 1).replace(/[\s,;:([–—-]+$/, '')}…`
}

/** For text that may be a raw brief (a worker's task, a name): when long it is refused, not cut. */
export function plainText(text: string, max = 70): string | null {
  return text.trim().length <= max ? plainTitle(text, max) : null
}

/** A project is a name, often hyphenated; never a path. */
export function plainProject(text: string): string | null {
  const t = text.trim()
  return /^[\w][\w .-]{0,39}$/.test(t) ? t : null
}

/** A Console route, or '' (which OpenLink draws as not clickable). */
export function route(open: string | null): string {
  return open && open.startsWith('/') && !open.startsWith('//') ? open : ''
}
