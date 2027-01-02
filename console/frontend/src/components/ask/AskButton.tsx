import { MessageSquare } from 'lucide-react'
import { MASTER_CONTROL } from '../../lib/names'
import { Kbd } from '../ui/Chip'
import { closeAsk, openAsk, useAsk } from './askStore'

/** The top bar's way into the ask drawer. */
export function AskButton() {
  const { open } = useAsk()
  return (
    <button
      type="button"
      onClick={() => (open ? closeAsk() : openAsk())}
      aria-label={`Ask ${MASTER_CONTROL}`}
      aria-expanded={open}
      aria-keyshortcuts="."
      title={`Ask ${MASTER_CONTROL} about this page`}
      className="flex h-[30px] shrink-0 items-center gap-1.5 rounded-md border border-line bg-tint/[0.03] px-2 text-[12px] text-fg-2 transition-colors duration-150 hover:border-accent/50 hover:text-fg"
    >
      <MessageSquare className="size-3.5" aria-hidden />
      <span className="hidden 2xl:inline">Ask</span>
      <Kbd>.</Kbd>
    </button>
  )
}
