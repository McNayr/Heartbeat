/** A panel of job rows, cut at ROW_LIMIT with "and N more". A staff job opens its report; another card its summary. */
import { useState, type ReactNode } from 'react'
import type { BoardTask } from '../../api/types'
import { absoluteTime, parseTs, relativeTime } from '../../lib/time'
import { useUrlPatch } from '../../lib/urlState'
import { MORE, Panel } from '../today/Panel'
import { jobName, jobPhrase, ROW_LIMIT, workTitle } from './workModel'

const OPEN = 'text-left text-[13px] text-fg hover:underline'

function JobRow({ task, action }: { task: BoardTask; action?: ReactNode }) {
  const patch = useUrlPatch()
  const [shown, setShown] = useState(false)
  const name = jobName(task)
  const phrase = jobPhrase(task)
  return (
    <li data-testid="work-row" className="rounded-card border border-line bg-panel/70 px-2 py-1.5">
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <button
            type="button"
            aria-expanded={name ? undefined : shown}
            onClick={() => (name ? patch({ job: name, report: '1' }, { replace: false }) : setShown(!shown))}
            className={OPEN}
          >
            {workTitle(task)}
          </button>
          <p className="text-[11.5px] text-fg-3">
            {task.assignee ?? 'unassigned'} ·{' '}
            <span title={absoluteTime(task.updated_at)}>{parseTs(task.updated_at) == null ? 'last change n/a' : `changed ${relativeTime(task.updated_at)}`}</span>
            {phrase && ` · ${phrase}`}
          </p>
        </div>
        {action}
      </div>
      {!name && shown && <p className="mt-1 text-[12px] break-words whitespace-pre-wrap text-fg-2">{task.summary || 'No description available here.'}</p>}
    </li>
  )
}

export function JobPanel({ label, title, tasks, action }: { label: string; title: string; tasks: BoardTask[]; action?: (task: BoardTask) => ReactNode }) {
  const [all, setAll] = useState(false)
  const hidden = all ? 0 : Math.max(0, tasks.length - ROW_LIMIT)
  return (
    <Panel label={label} title={title}>
      <ul className="grid gap-1.5">
        {(all ? tasks : tasks.slice(0, ROW_LIMIT)).map((task) => (
          <JobRow key={`${task.board}/${task.id}`} task={task} action={action?.(task)} />
        ))}
      </ul>
      {hidden > 0 && (
        <button type="button" onClick={() => setAll(true)} className={`${MORE} self-start`}>
          and {hidden} more
        </button>
      )}
    </Panel>
  )
}
