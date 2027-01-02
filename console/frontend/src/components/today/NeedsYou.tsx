/** Approvals and escalations only, and the link to the questions that can wait. */
import { Link, useSearchParams } from 'react-router'
import type { Overview } from '../../api/overview'
import type { NeedsYouItem } from '../../api/today'
import { QuestionsPanel } from '../questions/QuestionsPanel'
import { MORE } from './Panel'
import { plainText, plainTitle, route } from './plain'

const SHOWN = 3

export function NeedsYou({ items }: { items: NeedsYouItem[] }) {
  if (items.length === 0) return null
  return (
    <section aria-label="Needs you" className="rounded-panel border border-unranked/50 bg-unranked/10 p-2">
      <ul className="grid gap-1">
        {items.slice(0, SHOWN).map((item, i) => {
          const who = plainText(item.from, 40)
          const line = plainTitle(item.title, 100) ?? (who ? `${who} is waiting for you` : 'Something is waiting for you')
          return (
            <li key={item.id || i} data-testid="need-row" className="flex items-center gap-3 px-2">
              <span className="min-w-0 truncate text-[14px] text-fg">{line}</span>
              {route(item.open) && (
                <Link to={route(item.open)} aria-label={`Open: ${line}`} className="ml-auto shrink-0 rounded-md border border-unranked/60 px-3 py-0.5 text-[12.5px] text-fg hover:bg-tint/[0.06]">
                  Open
                </Link>
              )}
            </li>
          )
        })}
      </ul>
      {items.length > SHOWN && (
        <Link to="/office" className={`${MORE} px-2`}>
          and {items.length - SHOWN} more
        </Link>
      )}
    </section>
  )
}

/** The line, and under it the panel when the address asks for it: `?questions=1`, or `?question=<id>`. */
export function QuestionsLine({ questions }: { questions: Overview['questions'] }) {
  const [params, setParams] = useSearchParams()
  const focus = params.get('question')
  const open = focus !== null || params.has('questions')
  const close = () =>
    setParams((now) => {
      const next = new URLSearchParams(now)
      next.delete('question')
      next.delete('questions')
      return next
    })
  return (
    <>
      <QuestionsCount questions={questions} />
      {/* outside the count: the last answer takes the count to zero, and the panel must stay to say it was saved */}
      {open && <QuestionsPanel focus={focus} onClose={close} />}
    </>
  )
}

function QuestionsCount({ questions }: { questions: Overview['questions'] }) {
  if (!questions) return <p className="text-[12.5px] text-fg-3">Could not read your questions.</p>
  const { count, oldest_at } = questions
  if (count === 0) return null
  const oldest = oldest_at ? new Date(oldest_at * 1000).toLocaleDateString('en-US', { month: 'short', day: 'numeric' }) : null
  return (
    <p className="flex flex-wrap items-center gap-2 text-[12.5px] text-fg-3">
      <Link to="/?questions=1" className="rounded-md border border-accent/60 px-3 py-1 text-[13px] font-medium text-fg hover:bg-tint/[0.06]">
        Answer {count === 1 ? '1 question' : `${count} questions`} from Master Control
      </Link>
      <span>{count === 1 ? 'It can wait' : 'These can wait'}</span>
      {oldest && <span>oldest from {oldest}</span>}
    </p>
  )
}
