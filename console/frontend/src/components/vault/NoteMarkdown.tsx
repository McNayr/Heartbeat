/**
 * A note's Markdown. Raw HTML is never parsed (react-markdown without rehype-raw shows it as text), no remote image is
 * ever requested (only images stored in the vault), and a link either opens a note here or opens a web page in a new
 * tab on click. Live blocks (Bases, Dataview, Tasks) are drawn by live/.
 */
import type { ComponentProps, ReactNode } from 'react'
import ReactMarkdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { useVaultNote } from './api'
import { WIKI_HREF, parseWiki, remarkWikilinks, resolveLink, resolveRelative, section, stripComments } from './links'
import { remarkCallouts } from './live/callouts'
import { BaseLink, LiveBase, LiveBlock } from './live/Live'
import { OpenInObsidian, VaultImage } from './live/Parts'

export interface NoteContext {
  from: string
  paths: readonly string[]
  onOpen: (path: string, heading?: string | null) => void
}

const LIVE_BLOCK = /^language-(base|dataview|dataviewjs|tasks)$/
const IMAGE = /\.(png|jpe?g|gif|webp|bmp|avif)$/i

const LINK = 'cursor-pointer text-accent-strong underline decoration-accent/40 underline-offset-2 hover:decoration-accent'

function Placeholder({ children }: { children: ReactNode }) {
  return <span className="inline-block rounded-md border border-dashed border-line px-2 py-1 text-[11.5px] text-fg-3">{children}</span>
}

export function NoteLink({ dest, heading, context, children }: { dest: string | null; heading?: string | null; context: NoteContext; children: ReactNode }) {
  if (!dest) {
    return (
      <span className="text-fg-3 underline decoration-dashed underline-offset-2" title="Not found here">
        {children}
      </span>
    )
  }
  return (
    <button type="button" className={LINK} title={dest} onClick={() => context.onOpen(dest, heading)}>
      {children}
    </button>
  )
}

function Embed({ inner, context, depth }: { inner: string; context: NoteContext; depth: number }) {
  const { target, heading } = parseWiki(inner)
  const file = target.split('#')[0]
  const dest = resolveLink(target, context.from, context.paths)
  const note = useVaultNote(depth === 0 ? dest : null)
  if (/\.base$/i.test(file)) return <LiveBase target={file} view={heading} host={context.from} onOpen={context.onOpen} />
  if (IMAGE.test(file)) return <VaultImage target={inner} from={context.from} />
  if (!dest) return <Placeholder>Not shown: {file} (an attachment, or not found here)</Placeholder>
  const name = dest.slice(dest.lastIndexOf('/') + 1, -3)
  return (
    <div className="my-2 rounded-lg border border-line border-l-accent/50 px-3 py-2">
      <div className="mb-1 text-[11px] text-fg-3">
        Embedded:{' '}
        <NoteLink dest={dest} heading={heading} context={context}>
          {name}
        </NoteLink>
      </div>
      {depth === 0 && note.data && <NoteMarkdown source={section(note.data.body, heading)} context={{ ...context, from: dest }} depth={1} />}
      {depth === 0 && note.isError && <Placeholder>Could not load this note</Placeholder>}
    </div>
  )
}

function components(context: NoteContext, depth: number): Components {
  return {
    img: ({ alt, src }) => {
      const local = typeof src === 'string' && src && !/^([a-z][\w+.-]*:|\/\/)/i.test(src)
      if (!local) return <Placeholder>Image not shown: {alt || 'no description'}</Placeholder>
      let target = String(src)
      try {
        target = decodeURIComponent(target)
      } catch {
        // a stray % in a file name: use it as written
      }
      return <VaultImage target={target} from={context.from} alt={alt} />
    },
    a: ({ href = '', children }: ComponentProps<'a'>) => {
      if (href.startsWith(WIKI_HREF)) {
        let address = href.slice(WIKI_HREF.length)
        try {
          address = decodeURIComponent(address)
        } catch {
          // a hand-written address such as %zz: use it as written
        }
        const { target, heading } = parseWiki(address)
        if (/\.base$/i.test(target.split('#')[0])) {
          return (
            <BaseLink target={target} onOpen={context.onOpen}>
              {children}
            </BaseLink>
          )
        }
        return (
          <NoteLink dest={resolveLink(target, context.from, context.paths)} heading={heading} context={context}>
            {children}
          </NoteLink>
        )
      }
      if (/^(https?:|mailto:)/i.test(href) || href.startsWith('//')) {
        return (
          <a href={href} target="_blank" rel="noopener noreferrer">
            {children}
          </a>
        )
      }
      // an in-page anchor or a removed scheme: following it would leave the view
      if (!href || href.startsWith('#')) return <span>{children}</span>
      return (
        <NoteLink dest={resolveRelative(href, context.from, context.paths)} context={context}>
          {children}
        </NoteLink>
      )
    },
    pre: ({ node, children }) => {
      const code = node?.children[0]
      const classes = code && code.type === 'element' ? code.properties.className : undefined
      const lang = Array.isArray(classes) ? LIVE_BLOCK.exec(String(classes[0]))?.[1] : undefined
      if (Array.isArray(classes) && classes[0] === 'language-mermaid') {
        return (
          <div className="space-y-1">
            <p className="flex flex-wrap items-center gap-2">
              <Placeholder>Mermaid diagram: not drawn, its source is shown</Placeholder>
              <OpenInObsidian path={context.from} />
            </p>
            <pre>{children}</pre>
          </div>
        )
      }
      if (!lang || code?.type !== 'element') return <pre>{children}</pre>
      const source = code.children.map((c) => (c.type === 'text' ? c.value : '')).join('')
      return <LiveBlock lang={lang} source={source} from={context.from} onOpen={context.onOpen} />
    },
    div: ({ node: _node, ...props }) => {
      const inner = (props as { 'data-embed'?: string })['data-embed']
      return inner === undefined ? <div {...props} /> : <Embed inner={inner} context={context} depth={depth} />
    },
  }
}

export function NoteMarkdown({ source, context, depth = 0 }: { source: string; context: NoteContext; depth?: number }) {
  return (
    <div className="md">
      <ReactMarkdown remarkPlugins={[remarkGfm, remarkCallouts, remarkWikilinks]} components={components(context, depth)}>
        {stripComments(source)}
      </ReactMarkdown>
    </div>
  )
}
