import { SidePanel } from '../ui/SidePanel'
import type { UsageRecords } from './records'

/** The drawer a stat tile or a limit gauge opens: one row per record behind the number. */
export function RecordsPanel({ records, onClose }: { records: UsageRecords; onClose: () => void }) {
  return (
    <SidePanel open onClose={onClose} title={records.title} subtitle={`${records.rows.length} row${records.rows.length === 1 ? '' : 's'}`} testId="usage-records" width={520}>
      <p className="border-b border-line px-4 py-2 text-[11px] text-fg-3">{records.note}</p>
      {records.rows.length === 0 ? (
        <p className="px-4 py-3 text-[12px] text-fg-3">No rows behind this number.</p>
      ) : (
        <ul className="divide-y divide-line">
          {records.rows.map((r) => (
            <li key={r.key} data-testid="usage-record" className="flex items-start gap-3 px-4 py-2">
              <span className="min-w-0 flex-1">
                <span className="block truncate font-mono text-[12px] text-fg" title={r.name}>
                  {r.name}
                </span>
                <span className="block text-[11px] text-fg-3">{r.detail}</span>
              </span>
              <span className="shrink-0 font-mono text-[12px] tabular-nums text-fg">{r.value}</span>
            </li>
          ))}
        </ul>
      )}
    </SidePanel>
  )
}
