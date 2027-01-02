/** Obsidian callouts: a quote whose first line is `[!type]`, optionally `+` or `-` (foldable) and a title. */

interface MdNode {
  type: string
  value?: string
  children?: MdNode[]
  data?: { hName?: string; hProperties?: Record<string, unknown> }
}

const MARK = /^\[!([\w-]+)\]([+-]?)[ \t]*/

const TONES: [RegExp, string][] = [
  [/^(tip|hint|important|success|check|done)$/, 'border-l-active'],
  [/^(warning|caution|attention|question|help|faq|todo)$/, 'border-l-unranked'],
  [/^(danger|error|bug|failure|fail|missing)$/, 'border-l-attention'],
]

function transform(node: MdNode) {
  const first = node.children?.[0]
  const text = first?.type === 'paragraph' ? first.children?.[0] : undefined
  const mark = text?.type === 'text' ? MARK.exec(text.value ?? '') : null
  if (!first || !text || !mark) return
  const type = mark[1].toLowerCase()
  const fold = mark[2]
  text.value = text.value!.slice(mark[0].length)

  // the title ends at the first line break; what follows it belongs to the body
  const title: MdNode[] = []
  const rest = [...first.children!]
  while (rest.length) {
    const child = rest.shift()!
    if (child.type === 'break') break
    const cut = child.type === 'text' ? (child.value ?? '').indexOf('\n') : -1
    if (cut < 0) {
      title.push(child)
      continue
    }
    title.push({ type: 'text', value: child.value!.slice(0, cut) })
    rest.unshift({ type: 'text', value: child.value!.slice(cut + 1) })
    break
  }
  if (!title.some((c) => c.type !== 'text' || c.value?.trim())) title.splice(0, title.length, { type: 'text', value: type[0].toUpperCase() + type.slice(1) })

  const body = rest.filter((c) => c.type !== 'text' || c.value)
  const tone = TONES.find(([pattern]) => pattern.test(type))?.[1] ?? 'border-l-accent'
  node.data = {
    hName: fold ? 'details' : 'div',
    hProperties: {
      className: ['my-2', 'rounded-md', 'border', 'border-line', 'border-l-4', tone, 'px-3', 'py-2'],
      'data-callout': type,
      ...(fold === '+' ? { open: true } : {}),
    },
  }
  node.children = [
    { type: 'paragraph', children: title, data: { hName: fold ? 'summary' : 'div', hProperties: { className: fold ? ['cursor-pointer', 'font-semibold'] : ['font-semibold'] } } },
    ...(body.length ? [{ type: 'paragraph', children: body }] : []),
    ...node.children!.slice(1),
  ]
}

function walk(node: MdNode) {
  if (node.type === 'blockquote') transform(node)
  node.children?.forEach(walk)
}

export function remarkCallouts() {
  return (tree: unknown) => walk(tree as MdNode)
}
