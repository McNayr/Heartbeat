/**
 * What the Chief of Staff says out loud for a reply (design part 3, item 5): the words, without the markdown;
 * no code, tables or bare links ("I put the code on screen."); at most a few sentences ("The rest is on screen.").
 * The full reply is always on screen.
 */

export interface SpokenOptions {
  /** Sentences to say at most (default 3). */
  maxSentences?: number
  /** Characters to say at most, notes aside (default 400). */
  maxChars?: number
}

const FENCE = /^\s*(`{3,}|~{3,})/
const TABLE_RULE = /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$/
const HORIZONTAL_RULE = /^\s*([-*_])(\s*\1){2,}\s*$/
const HEADING = /^\s{0,3}#{1,6}\s+/
const LIST_ITEM = /^\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?/
const QUOTE = /^\s*>+\s?/
const BARE_URL = /\bhttps?:\/\/[^\s<>()[\]]*[^\s<>()[\].,;:!?'"]/g
const END_MARK = /[.!?:;…]$/

/** Inline code worth reading aloud: a short word or two, not a path, a command or an expression. */
const readable = (code: string) => code.length <= 32 && !/[/\\=(){};<>$|]/.test(code) && code.trim().split(/\s+/).length <= 3

export function spokenText(markdown: string, { maxSentences = 3, maxChars = 400 }: SpokenOptions = {}): string {
  const notes = { code: false, table: false, link: false }
  const blocks: string[] = []
  let paragraph: string[] = []
  const endParagraph = () => {
    if (paragraph.length) blocks.push(paragraph.join(' '))
    paragraph = []
  }

  const lines = markdown.replace(/\r\n?/g, '\n').split('\n')
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]!
    const fence = FENCE.exec(line)
    if (fence) {
      // a code block: skip to its closing fence (or the end)
      endParagraph()
      notes.code = true
      const mark = fence[1]!
      while (i + 1 < lines.length && !lines[i + 1]!.trim().startsWith(mark)) i++
      i++
      continue
    }
    if (line.includes('|') && i + 1 < lines.length && TABLE_RULE.test(lines[i + 1]!)) {
      // a table: its header, its rule and every row after it
      endParagraph()
      notes.table = true
      i++
      while (i + 1 < lines.length && lines[i + 1]!.includes('|')) i++
      continue
    }
    if (!line.trim() || HORIZONTAL_RULE.test(line)) {
      endParagraph()
      continue
    }
    if (HEADING.test(line) || LIST_ITEM.test(line)) {
      // a heading or a list item is a sentence of its own
      endParagraph()
      blocks.push(line.replace(HEADING, '').replace(/\s#+\s*$/, '').replace(LIST_ITEM, ''))
      continue
    }
    paragraph.push(line.replace(QUOTE, ''))
  }
  endParagraph()

  const words = blocks
    .map((block) => {
      const text = block
        .replace(/`([^`\n]+)`/g, (_m, code: string) => {
          if (readable(code)) return code
          notes.code = true
          return ''
        })
        .replace(/!\[[^\]]*\]\([^)]*\)/g, '') // images are on screen
        .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1') // a link says its text
        .replace(/<https?:\/\/[^>]+>/g, () => {
          notes.link = true
          return ''
        })
        .replace(BARE_URL, () => {
          notes.link = true
          return ''
        })
        .replace(/<\/?[a-zA-Z][^>]*>/g, '') // HTML tags
        .replace(/\p{Extended_Pictographic}|\uFE0F|\u200D/gu, '') // emoji
        .replace(/\*+|~~/g, '')
        .replace(/(^|[^\w])_+(?=\w)/g, '$1')
        .replace(/(\w)_+(?=[^\w]|$)/g, '$1')
        .replace(/\s+/g, ' ')
        .replace(/\s+([.,!?;:])/g, '$1')
        .trim()
      return text && !END_MARK.test(text) ? `${text}.` : text
    })
    .filter((text) => text && !/^[.,!?;:]+$/.test(text))
    .join(' ')

  const sentences = words ? words.split(/(?<=[.!?…])\s+/) : []
  const said: string[] = []
  let length = 0
  let rest = false
  for (const sentence of sentences) {
    if (said.length >= maxSentences || length + sentence.length > maxChars) {
      rest = true
      break
    }
    said.push(sentence)
    length += sentence.length + 1
  }
  if (!said.length && sentences.length) {
    // one very long sentence: cut it at a word
    const cut = sentences[0]!.slice(0, maxChars)
    said.push(`${cut.slice(0, Math.max(cut.lastIndexOf(' '), 1)).replace(/[\s,;:]+$/, '')}…`)
  }

  return [
    ...said,
    notes.code && 'I put the code on screen.',
    notes.table && 'I put a table on screen.',
    notes.link && 'I put the link on screen.',
    rest && 'The rest is on screen.',
  ]
    .filter(Boolean)
    .join(' ')
}
