/** The goals and the projects that serve each. Read-only. */
import { Fragment } from 'react'
import { Link } from 'react-router'
import { useGoals } from '../../api/goals'
import { usePortfolio } from '../../api/queries'
import { Panel } from './Panel'

export function GoalsPanel() {
  const query = useGoals()
  const portfolio = usePortfolio()
  const data = query.data

  if (!data) {
    if (!query.isError) return null
    return <Panel label="Goals" title="Your goals were not read" />
  }
  // switched off: no file is set, so there is nothing to say
  if (data.state === 'none' && data.file === null) return null
  if (data.state === 'none' && query.isError) return <Panel label="Goals" title="Your goals were not read" />
  if (data.state === 'unread') {
    return (
      <Panel label="Goals" title="Your goals were not read">
        {data.error && <p className="text-[12.5px] text-fg-2">{data.error}</p>}
      </Panel>
    )
  }
  if (data.state === 'none') return <Panel label="Goals" title="No goals yet" />

  const find = (name: string) => portfolio.data?.projects.find((p) => [p.slug, p.name].some((known) => known.toLowerCase() === name.toLowerCase()))
  return (
    <Panel label="Goals" title={data.goals.length === 1 ? '1 goal' : `${data.goals.length} goals`}>
      {query.isError && <p className="text-[12.5px] text-fg-2">Not refreshed: this is the last list that was read.</p>}
      <ul className="flex flex-col gap-1.5">
        {data.goals.map((goal, i) => (
          <li key={i} className="min-w-0 break-words">
            <p className="text-[13px] text-fg">{goal.name}</p>
            {goal.projects.length > 0 && (
              <p className="text-[12px] text-fg-3">
                Projects:{' '}
                {goal.projects.map((name, j) => {
                  const project = find(name)
                  return (
                    <Fragment key={name}>
                      {j > 0 && ', '}
                      {project ? (
                        <Link to={`/projects?${new URLSearchParams({ project: project.slug }).toString()}`} className="text-fg-2 hover:text-fg hover:underline">
                          {project.name}
                        </Link>
                      ) : (
                        name
                      )}
                    </Fragment>
                  )
                })}
              </p>
            )}
          </li>
        ))}
      </ul>
    </Panel>
  )
}
