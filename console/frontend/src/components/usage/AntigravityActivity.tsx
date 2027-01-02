import type { UsageAntigravity } from '../../api/types'
import { Section } from '../chrome/Section'
import { fmtInt, windowLabel } from './format'

/**
 * Antigravity (agy) rows of the Usage view: conversations and steps per local day. agy's store has no token
 * counts (its steps are undecoded protobuf), so these numbers never enter the token tables or totals.
 */
export function AntigravityActivity({ agy }: { agy: UsageAntigravity }) {
  return (
    <Section
      title="Antigravity"
      data-testid="usage-antigravity"
      hint="conversations and steps per day · agy's store keeps no token counts, so agy is not in the token totals · a conversation lands on the day it last changed"
    >
      <div className="px-4 pb-3">
      {!agy.available ? (
        <p className="text-[12px] text-fg-3">
          Could not read <span className="font-mono">~/.gemini/antigravity-cli/conversation_summaries.db</span>: <span className="font-mono text-attention">{agy.error ?? 'unknown error'}</span>
        </p>
      ) : agy.by_day.length === 0 ? (
        <p className="text-[12px] text-fg-4">No Antigravity conversations in this window.</p>
      ) : (
        <table className="w-full max-w-[420px] text-[12px]">
          <thead>
            <tr className="text-left text-micro text-fg-4">
              <th className="py-1 pr-2 font-normal">day</th>
              <th className="px-2 py-1 text-right font-normal">conversations</th>
              <th className="px-2 py-1 text-right font-normal">steps</th>
            </tr>
          </thead>
          <tbody className="font-mono text-[11.5px]">
            {agy.by_day.map((d) => (
              <tr key={d.date} data-testid="agy-day-row" data-date={d.date} className="border-t border-line">
                <td className="py-1 pr-2 text-fg-2">{windowLabel(d.date, d.date)}</td>
                <td className="px-2 py-1 text-right text-fg-2" data-testid="agy-day-sessions">
                  {fmtInt(d.sessions)}
                </td>
                <td className="px-2 py-1 text-right text-fg-2" data-testid="agy-day-steps">
                  {fmtInt(d.steps)}
                </td>
              </tr>
            ))}
          </tbody>
          <tfoot className="font-mono text-[11.5px]">
            <tr className="border-t border-line-strong">
              <td className="py-1 pr-2 text-fg-3">total</td>
              <td className="px-2 py-1 text-right text-fg" data-testid="agy-total-sessions">
                {fmtInt(agy.totals.sessions)}
              </td>
              <td className="px-2 py-1 text-right text-fg" data-testid="agy-total-steps">
                {fmtInt(agy.totals.steps)}
              </td>
            </tr>
          </tfoot>
        </table>
      )}
      </div>
    </Section>
  )
}
