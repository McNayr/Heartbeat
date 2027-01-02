/** "3 are being built": title, who and when it last changed. Opening a row is the one action. */
import type { BoardTask } from '../../api/types'
import { JobPanel } from './JobPanel'

export function BuildingPanel({ tasks }: { tasks: BoardTask[] }) {
  if (tasks.length === 0) return null
  return <JobPanel label="Being built" title={`${tasks.length} ${tasks.length === 1 ? 'is' : 'are'} being built`} tasks={tasks} />
}
