/** "2 jobs are blocked", oldest first. Each row offers a draft to Master Control; nothing is sent until you press Send. */
import type { BoardTask } from '../../api/types'
import { MASTER_CONTROL } from '../../lib/names'
import { openAsk, quoted } from '../ask/askStore'
import { JobPanel } from './JobPanel'
import { workTitle } from './workModel'

function ask(task: BoardTask) {
  const title = workTitle(task)
  openAsk({
    about: { title, link: `/work?${new URLSearchParams({ pane: 'board', q: task.id })}` },
    draft: `What is holding ${quoted(title)} up, and what do you need from me?`,
  })
}

export function BlockedPanel({ tasks }: { tasks: BoardTask[] }) {
  if (tasks.length === 0) return null
  return (
    <JobPanel
      label="Blocked"
      title={`${tasks.length} ${tasks.length === 1 ? 'job is' : 'jobs are'} blocked`}
      tasks={tasks}
      action={(task) => (
        <button
          type="button"
          onClick={() => ask(task)}
          className="shrink-0 rounded-md border border-line-strong bg-tint/5 px-2 py-0.5 text-[12px] text-fg-2 hover:text-fg"
        >
          Ask {MASTER_CONTROL} about it
        </button>
      )}
    />
  )
}
