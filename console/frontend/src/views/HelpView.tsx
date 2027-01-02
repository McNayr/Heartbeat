/**
 * Help with a computer problem, coaching only: warnings, one message to copy, and a request for the assistant. The page
 * has no field to type in, takes no code, and starts, downloads or links to nothing.
 */
import { useId, useState, type ReactNode } from 'react'
import { PageHeader } from '../components/chrome/PageHeader'
import { askFor, copyText, useChatAvailable } from '../components/help/handoff'
import { CALL_ME, HELPER_PROMPT, OWN_PROMPT } from '../components/help/words'
import { MASTER_CONTROL } from '../lib/names'

const BUTTON = 'self-start rounded-md border border-line-strong bg-tint/[0.03] px-3 py-1.5 text-[13px] font-medium text-fg hover:border-accent/60'

function CopyButton({ label, text }: { label: string; text: string }) {
  const [copied, setCopied] = useState<boolean | null>(null)
  return (
    <>
      <button type="button" className={BUTTON} onClick={() => void copyText(text).then(setCopied)}>
        {label}
      </button>
      {copied != null && (
        <p role="status" className="text-fg-3">
          {copied ? 'Copied.' : 'Could not copy. Select the text below and copy it yourself.'}
        </p>
      )}
      {copied === false && (
        <p data-testid="copy-by-hand" className="rounded-md border border-line bg-tint/[0.04] p-2.5 whitespace-pre-wrap text-fg select-all">
          {text}
        </p>
      )}
    </>
  )
}

/** Opens the drawer with the request ready; without chat, copies it for whatever assistant he uses. */
function AssistantButton({ label, about, prompt }: { label: string; about: string; prompt: string }) {
  if (!useChatAvailable()) return <CopyButton label="Copy for your assistant" text={prompt} />
  return (
    <button type="button" className={BUTTON} onClick={() => askFor(about, prompt)}>
      {label}
    </button>
  )
}

function Card({ title, intro, children }: { title: string; intro: string; children: ReactNode }) {
  const id = useId()
  return (
    <section aria-labelledby={id} className="glass flex flex-col gap-3 rounded-panel p-4 text-[13.5px] leading-relaxed text-fg-2">
      <div>
        <h2 id={id} className="text-[17px] font-semibold text-fg">
          {title}
        </h2>
        <p>{intro}</p>
      </div>
      {children}
    </section>
  )
}

export function HelpView() {
  return (
    <section aria-label="Help view" className="flex size-full flex-col">
      <PageHeader title="Help" />
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto grid max-w-[980px] items-start gap-3 px-5 py-4 lg:grid-cols-2">
          <Card title="Help someone" intro="Talk a person you know through a computer problem.">
            <p className="font-medium text-fg">Only help someone you know. If they contacted you out of the blue, or it involves money, stop.</p>
            <p>Not on the phone yet?</p>
            <CopyButton label="Copy message" text={CALL_ME} />
            <h3 className="font-medium text-fg">What's wrong?</h3>
            <AssistantButton label="Help me talk them through it" about="Help someone" prompt={HELPER_PROMPT} />
            <p className="text-fg-3">{MASTER_CONTROL} can't see their computer. Ask them to tell you what they see.</p>
          </Card>
          <Card title="Get help" intro="Get help from someone you know.">
            <p data-testid="scam-warning" className="rounded-card border border-unranked/60 bg-tint/[0.04] p-3 text-fg">
              <strong className="text-unranked">Stop and read this.</strong> Never let a stranger into your computer if they called, texted, emailed or popped up on your screen first.
              Never trust anyone who says they are your bank, Microsoft, Apple, the government or a delivery company. Never trust anyone who asks for money or gift cards, or tells you to hurry or
              keep it secret. Never read out a code or password to anyone who contacts you.
            </p>
            <p>Call someone you know, on a number you already had.</p>
            <p>Or start with your own assistant.</p>
            <AssistantButton label={`Ask ${MASTER_CONTROL}`} about="Get help" prompt={OWN_PROMPT} />
          </Card>
        </div>
      </div>
    </section>
  )
}
