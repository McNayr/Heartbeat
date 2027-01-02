import { Link } from 'react-router'
import type { WorkingItem } from '../../api/today'
import { MORE, Panel } from './Panel'
import { OpenLink } from './parts'
import { plainProject, plainText, route } from './plain'
import { workingWords } from './sentence'
import { duration } from './time'

const SHOWN = 5

/** Who is at work, not counting the reader's own session; one entry per named person, their working job first. */
export function workers(items: WorkingItem[]): WorkingItem[] {
  const at = new Map<string, number>()
  const found: WorkingItem[] = []
  for (const item of items) {
    if (item.who === 'You') continue
    // lower-case names are runtimes ("agent", "codex") and "Another agent" is nobody in particular: each row is one more
    const named = /^\p{Lu}/u.test(item.who) && item.who !== 'Another agent'
    const i = named ? at.get(item.who) : undefined
    if (i === undefined) {
      if (named) at.set(item.who, found.length)
      found.push(item)
    } else if (item.state === 'working' && found[i]?.state !== 'working') found[i] = item
  }
  return found
}

const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)

/** `items` is null when who is working could not be read. `counted`: the page's sentence already gives the number. */
export function WorkingNow({ items, counted }: { items: WorkingItem[] | null; counted: boolean }) {
  if (!items) return <Panel label="Working now" title="Could not read who is working" />
  const people = workers(items)
  // a blocked person is listed as waiting, and is not counted as working
  const busy = people.filter((p) => p.state === 'working').length
  return (
    <Panel label="Working now" title={counted ? 'Working now' : busy === 0 ? 'Nobody is working right now' : capital(workingWords(busy))}>
      <ul className="grid grid-cols-1 gap-0.5">
        {people.slice(0, SHOWN).map((item, i) => {
          const project = plainProject(item.project)
          const task = plainText(item.what, 60) ?? (project ? `working on ${project}` : 'working')
          return (
            <li key={item.id || i}>
              <OpenLink to={route(item.open)} data-testid="worker-row" className="flex items-baseline gap-2 rounded-md px-1 py-0.5 text-[12.5px]">
                <span className="max-w-[50%] shrink-0 truncate font-semibold text-fg">{plainText(item.who, 40) ?? 'Someone'}</span>
                <span className="min-w-0 truncate text-fg-2">{task}</span>
                <span className="ml-auto shrink-0 text-[11px] text-fg-3">
                  {item.state === 'blocked' && 'waiting · '}
                  {duration(item.since) ?? 'n/a'}
                </span>
              </OpenLink>
            </li>
          )
        })}
      </ul>
      {people.length > SHOWN && (
        <Link to="/agents" className={MORE}>
          and {people.length - SHOWN} more
        </Link>
      )}
    </Panel>
  )
}
