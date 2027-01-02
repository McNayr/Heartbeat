/** Obsidian link resolution over the note paths the tree lists, and the remark plugin that finds `[[…]]`. */

const folderOf = (path: string) => path.slice(0, Math.max(path.lastIndexOf('/'), 0))

/** The note a wikilink means, seen from `from`: exact path, then the same folder, then the shallowest. */
export function resolveLink(target: string, from: string, paths: readonly string[]): string | null {
  const name = target.split('#')[0].trim()
  if (!name) return from
  if (name.split('/').includes('..')) return null
  const want = name.replace(/\.md$/i, '').toLowerCase()
  const key = (p: string) => p.slice(0, -3).toLowerCase()
  const matches = paths.filter((p) => key(p) === want || key(p).endsWith(`/${want}`))
  const depth = (p: string) => p.split('/').length
  return (
    matches.find((p) => key(p) === want) ??
    matches.find((p) => folderOf(p) === folderOf(from)) ??
    [...matches].sort((a, b) => depth(a) - depth(b) || a.localeCompare(b))[0] ??
    null
  )
}

/** An ordinary Markdown link to another note: `href` read from `from`'s folder, else as a wikilink target. */
export function resolveRelative(href: string, from: string, paths: readonly string[]): string | null {
  let decoded = href
  try {
    decoded = decodeURIComponent(href)
  } catch {
    // a stray % in a file name: use it as written
  }
  const [file] = decoded.split('#')
  const parts = file.startsWith('/') ? [] : folderOf(from).split('/').filter(Boolean)
  for (const part of file.split('/')) {
    if (part === '..') {
      if (!parts.length) return null
      parts.pop()
    } else if (part && part !== '.') parts.push(part)
  }
  const joined = parts.join('/')
  return paths.includes(joined) ? joined : resolveLink(file, from, paths)
}

export interface WikiRef {
  target: string
  label: string
  heading: string | null
}

export function parseWiki(inner: string): WikiRef {
  const [rawTarget, ...alias] = inner.split('|')
  const target = rawTarget.replace(/\\$/, '').trim()
  const [name, ...rest] = target.split('#')
  const heading = rest.join('#').trim() || null
  const label = alias.join('|').trim() || [name.trim(), heading].filter(Boolean).join(' › ')
  return { target, label, heading }
}

// a code fence, a code span, a closed comment, or an unclosed one that opens a line
const COMMENT = /(^[ \t]*(```+|~~~+)[\s\S]*?(?:^[ \t]*\2[`~]*[ \t]*$|(?![\s\S])))|(`+)(?:(?!\3|\n[ \t]*\n)[\s\S])*?\3|%%[\s\S]*?%%|^[ \t]*%%(?![\s\S]*?%%)[\s\S]*/gm

/** Without Obsidian's `%% comments %%`; in code they stay as written. */
export function stripComments(source: string): string {
  return source.replace(COMMENT, (match, fence, _marker, ticks) => (fence || ticks ? match : ''))
}

/** A heading's Markdown as the page shows its text, to find the element a search hit names. */
export function plainHeading(heading: string): string {
  const plain = (text: string) =>
    text
      .replace(/!?\[\[([^[\]\n]+)\]\]/g, (_, inner: string) => parseWiki(inner).label)
      .replace(/!\[[^\]]*\]\([^)]*\)/g, '')
      .replace(/\[([^\]]*)\](?:\([^)]*\)|\[[^\]]*\])/g, '$1')
      .replace(/(\*\*|~~|\*)(?=\S)(.*?\S)\1/g, '$2')
      .replace(/(?<![\p{L}\p{N}])(__|_)(?=\S)(.*?\S)\1(?![\p{L}\p{N}])/gu, '$2')
      .replace(/\\([!-/:-@[-`{-~])/g, '$1')
  // odd parts are code spans: their text is shown as written
  return stripComments(heading)
    .replace(/\s+#+\s*$/, '')
    .split(/`([^`]+)`/)
    .map((part, i) => (i % 2 ? part : plain(part)))
    .join('')
    .trim()
}

export const WIKI_HREF = '#wiki='
const WIKI = /!?\[\[([^[\]\n]+)\]\]/g
const EMBED = /!\[\[([^[\]\n]+)\]\]/g

interface MdNode {
  type: string
  value?: string
  url?: string
  children?: MdNode[]
  data?: { hName?: string; hProperties?: Record<string, string> }
}

function splitText(value: string): MdNode[] {
  const out: MdNode[] = []
  let at = 0
  for (const match of value.matchAll(WIKI)) {
    if (match.index > at) out.push({ type: 'text', value: value.slice(at, match.index) })
    const { target, label } = parseWiki(match[1])
    out.push({ type: 'link', url: WIKI_HREF + encodeURIComponent(target), children: [{ type: 'text', value: label }] })
    at = match.index + match[0].length
  }
  if (at < value.length) out.push({ type: 'text', value: value.slice(at) })
  return out
}

/** A paragraph holding only `![[…]]` embeds becomes one block (`div[data-embed]`) each. */
function embedBlocks(node: MdNode): MdNode[] | null {
  if (node.type !== 'paragraph' || node.children?.length !== 1 || node.children[0].type !== 'text') return null
  const value = node.children[0].value ?? ''
  const found = [...value.matchAll(EMBED)]
  if (!found.length || value.replace(EMBED, '').trim()) return null
  return found.map((m) => ({ type: 'paragraph', children: [], data: { hName: 'div', hProperties: { 'data-embed': m[1] } } }))
}

/** `> [!note] Title` loses its marker; without a title the type's name stands in for it. */
function callout(node: MdNode) {
  const paragraph = node.children?.[0]
  const first = paragraph?.type === 'paragraph' ? paragraph.children?.[0] : undefined
  const marker = first?.type === 'text' ? /^\[!([\w-]+)\][+-]?[ \t]*/.exec(first.value ?? '') : null
  if (!paragraph?.children || !first || !marker) return
  const rest = (first.value ?? '').slice(marker[0].length)
  const [title, ...body] = rest.split('\n')
  const untitled = !title && (body.length > 0 || paragraph.children.length === 1)
  const name = marker[1][0].toUpperCase() + marker[1].slice(1).toLowerCase()
  const head: MdNode[] = untitled ? [{ type: 'strong', children: [{ type: 'text', value: name }] }] : [{ type: 'text', value: title }]
  const tail: MdNode[] = body.length ? [{ type: 'break' }, { type: 'text', value: body.join('\n') }] : []
  paragraph.children.splice(0, 1, ...head, ...tail)
}

function walk(node: MdNode) {
  if (!node.children || node.type === 'link' || node.type === 'linkReference') return
  if (node.type === 'blockquote') callout(node)
  node.children = node.children.flatMap((child) => {
    const embeds = embedBlocks(child)
    if (embeds) return embeds
    if (child.type === 'text') return splitText(child.value ?? '')
    walk(child)
    return [child]
  })
}

/** Code spans and blocks are their own node types, so `[[…]]` inside them stays as written. */
export function remarkWikilinks() {
  return (tree: unknown) => walk(tree as MdNode)
}

/** The part of a note under one heading, up to the next heading of the same or a higher level; all of it if absent. */
export function section(body: string, heading: string | null): string {
  if (!heading) return body
  const lines = body.split('\n')
  const level = (line: string) => /^(#{1,6})\s/.exec(line)?.[1].length ?? 0
  const start = lines.findIndex((l) => level(l) > 0 && l.replace(/^#+\s+/, '').trim().toLowerCase() === heading.toLowerCase())
  if (start < 0) return body
  const end = lines.findIndex((l, i) => i > start && level(l) > 0 && level(l) <= level(lines[start]))
  return lines.slice(start, end < 0 ? undefined : end).join('\n')
}
