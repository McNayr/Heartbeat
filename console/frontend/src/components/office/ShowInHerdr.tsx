/**
 * "Show in Herdr": brings one terminal into view in the Herdr window (POST /api/office/show/{terminal}), only when
 * the CEO clicks, and says what happened right beside the button.
 */
import { useState } from 'react'
import { MonitorUp } from 'lucide-react'
import { showInHerdr } from '../../api/queries'
import { cn } from '../../lib/cn'
import { rawText, sendWords } from '../../lib/noAnswer'
import { RawDetail } from '../ui/NoAnswer'

export function ShowInHerdrButton({ terminal, what, className, disabled = false }: { terminal: string; what: string; className?: string; disabled?: boolean }) {
  const [busy, setBusy] = useState(false)
  const [outcome, setOutcome] = useState<{ ok: boolean; text: string; raw?: string } | null>(null)
  const click = async () => {
    setBusy(true)
    setOutcome(null)
    try {
      const r = await showInHerdr(terminal)
      setOutcome({ ok: r.ok, text: r.message })
    } catch (err) {
      setOutcome({ ok: false, text: sendWords('the request'), raw: rawText(err) })
    } finally {
      setBusy(false)
    }
  }
  return (
    <span className={cn('office-herdr', className)}>
      <button type="button" className="office-herdr-btn" aria-label={`Show ${what} in Herdr`} disabled={disabled || busy} onClick={() => void click()}>
        <MonitorUp className="size-3" aria-hidden />
        {busy ? 'Showing…' : 'Show in Herdr'}
      </button>
      {outcome && (
        <span role={outcome.ok ? 'status' : 'alert'} data-testid="herdr-outcome" data-ok={String(outcome.ok)} className={cn('office-herdr-outcome', outcome.ok ? 'is-ok' : 'is-error')}>
          {outcome.text}
        </span>
      )}
      {outcome?.raw && <RawDetail text={outcome.raw} />}
    </span>
  )
}
