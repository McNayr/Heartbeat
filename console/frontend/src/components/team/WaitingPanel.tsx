/**
 * Who waits on him. A permission prompt is answered by the same card, on the same terminal row, as under Sessions;
 * everything else gets a way to the place where it can be answered.
 */
import { useQueryClient } from '@tanstack/react-query'
import { useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import { qk } from '../../api/queries'
import type { HerdrAgent } from '../../api/types'
import { ApprovalControls } from '../agents/ApprovalControls'
import { ShowInHerdrButton } from '../office/ShowInHerdr'
import '../office/office.css'
import { waitingCounts, type WaitingItem } from './teamModel'

export function Panel({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="glass rounded-panel px-4 py-3">
      <h2 className="mb-2 text-[13.5px] font-semibold text-fg">{title}</h2>
      {children}
    </section>
  )
}

/** A cut list says how much it left out, and opens all of it. */
export function More({ count, onClick }: { count: number; onClick: () => void }) {
  if (count <= 0) return null
  return (
    <button type="button" onClick={onClick} className="mt-2 text-[12px] text-fg-3 underline underline-offset-2 hover:text-fg">
      and {count} more
    </button>
  )
}

const LIMIT = 3

export function WaitingPanel({ items, terminals, disabled }: { items: WaitingItem[]; terminals: HerdrAgent[]; disabled: boolean }) {
  const qc = useQueryClient()
  const [all, setAll] = useState(false)
  // Cards that sent an answer stay up, so what became of it can be read once the prompt is gone.
  const [answered, setAnswered] = useState<{ item: WaitingItem; agent: HerdrAgent }[]>([])

  const gone = answered.filter((a) => !items.some((i) => i.key === a.item.key))
  if (!items.length && !gone.length) return null
  const shown = all ? items : items.slice(0, LIMIT)
  const rows = [
    ...shown.map((item) => ({ item, agent: item.agent, waiting: true })),
    ...gone.map(({ item, agent }) => {
      const now = terminals.find((t) => t.id === agent.id)
      return { item, agent: now ?? { ...agent, state: 'idle' as const, blocked_kind: null }, waiting: false }
    }),
  ]
  const title = waitingCounts(items).join(', ') || 'Answered'

  const onAnswered = (item: WaitingItem, agent: HerdrAgent) => {
    setAnswered((list) => [...list.filter((a) => a.item.key !== item.key), { item, agent }])
    void qc.invalidateQueries({ queryKey: qk.office })
  }

  return (
    <Panel title={title}>
      <ul className="space-y-3">
        {rows.map(({ item, agent, waiting }) => (
          <li key={item.key} data-testid="waiting-item">
            <p className="text-[13px] font-medium text-fg">{item.who}</p>
            {agent ? (
              <div className="-mx-3">
                <ApprovalControls agent={agent} onAnswered={() => onAnswered(item, agent)} disabled={disabled} />
              </div>
            ) : (
              waiting && <p className="text-[12.5px] text-fg-2">{item.note}</p>
            )}
            {waiting && !agent && item.terminal && <ShowInHerdrButton terminal={item.terminal} what={item.who === 'A terminal' || item.who === 'Your terminal' ? item.who.toLowerCase() : `${item.who}'s terminal`} disabled={disabled} />}
            {waiting && item.chat && (
              <Link to="/chat" className="text-[12px] font-medium text-accent hover:underline">
                Open the chat
              </Link>
            )}
          </li>
        ))}
      </ul>
      <More count={items.length - shown.length} onClick={() => setAll(true)} />
    </Panel>
  )
}
