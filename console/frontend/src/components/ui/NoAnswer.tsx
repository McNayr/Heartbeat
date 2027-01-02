/** How a request that got no answer is shown: the words of lib/noAnswer.ts, and the raw text to copy. */
import { useState } from 'react'
import { cn } from '../../lib/cn'
import { isNoAnswer, readWords, useRetries } from '../../lib/noAnswer'

/** The raw text, closed until asked for, with a copy button. */
export function RawDetail({ text, className }: { text: string; className?: string }) {
  const [copied, setCopied] = useState<boolean | null>(null)
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
    } catch {
      setCopied(false)
    }
  }
  return (
    <details className={cn('text-[11.5px] text-fg-3', className)}>
      <summary className="cursor-pointer">Details</summary>
      <pre className="mt-1 font-mono break-words whitespace-pre-wrap">{text}</pre>
      <button type="button" onClick={() => void copy()} className="mt-1 underline underline-offset-2 hover:text-fg">
        {copied ? 'Copied' : 'Copy'}
      </button>
      {copied === false && <span className="ml-2">Could not copy. Select the text instead.</span>}
    </details>
  )
}

/** The line under "Could not read …" when that was because nothing answered; nothing otherwise. */
export function NoAnswerLine({ error, className }: { error: unknown; className?: string }) {
  const retries = useRetries(error)
  if (!isNoAnswer(error)) return null
  return <p className={cn('text-[12.5px] text-fg-2', className)}>{readWords(retries)}</p>
}
