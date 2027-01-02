/** A note of the Kanban plugin (`kanban-plugin` in its properties): `##` lanes of checklist cards, read-only. */
import type { ReactNode } from 'react'

export interface Lane {
  title: string
  archived: boolean
  cards: { done: boolean; text: string }[]
}

export function parseKanban(body: string): { lanes: Lane[]; skipped: number } {
  const lanes: Lane[] = []
  let archived = false
  let skipped = 0
  for (const line of body.split('\n')) {
    if (line.startsWith('%% kanban:settings')) break
    const lane = /^##\s+(.*)$/.exec(line)
    const card = /^- \[(.)\]\s?(.*)$/.exec(line)
    const current = lanes[lanes.length - 1]
    if (lane) lanes.push({ title: lane[1].trim(), archived, cards: [] })
    else if (line.trim() === '***') archived = true
    else if (card && current) current.cards.push({ done: card[1] !== ' ', text: card[2] })
    else if (/^(\t| {2,})/.test(line) && current?.cards.length) current.cards[current.cards.length - 1].text += `\n${line.replace(/^(\t| {2,4})/, '')}`
    else if (line.trim() && line.trim() !== '**Complete**') skipped += 1
  }
  return { lanes, skipped }
}

export function KanbanNote({ body, render }: { body: string; render: (markdown: string) => ReactNode }) {
  const { lanes, skipped } = parseKanban(body)
  const board = (shown: Lane[]) => (
    <div className="flex gap-2 overflow-x-auto">
      {shown.map((lane, i) => (
        <section key={i} aria-label={lane.title} className="w-[240px] shrink-0 rounded-panel border border-line bg-panel/60 p-2">
          <h3 className="mb-1 text-[12.5px] font-semibold text-fg-2">
            {lane.title} <span className="text-fg-3">{lane.cards.length}</span>
          </h3>
          <ul className="space-y-1.5">
            {lane.cards.map((card, j) => (
              <li key={j} className="flex gap-2 rounded-card border border-line p-2 text-[12.5px]">
                <input type="checkbox" checked={card.done} disabled readOnly aria-label={card.done ? 'done' : 'not done'} />
                <div className="min-w-0">{render(card.text)}</div>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  )
  const archive = lanes.filter((l) => l.archived)
  return (
    <div className="space-y-2">
      {skipped > 0 && (
        <p role="alert" className="text-[12px] text-unranked">
          {skipped} {skipped === 1 ? 'line is' : 'lines are'} not part of a lane or card and not drawn. Open in Obsidian to see the whole note.
        </p>
      )}
      {board(lanes.filter((l) => !l.archived))}
      {archive.length > 0 && (
        <details>
          <summary className="cursor-pointer text-[12px] text-fg-3">Archive</summary>
          {board(archive)}
        </details>
      )}
    </div>
  )
}
