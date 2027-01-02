import { useQuery } from '@tanstack/react-query'
import { ApiError, apiBase, fetchRead, fixtureResponse, usingFixtures } from '../../api/client'
import { useLive } from '../../state/live'
import type { RunsDocument } from './runsModel'

const PATH = '/api/runs'

async function readRuns(): Promise<RunsDocument> {
  let status: number
  let body: unknown
  if (usingFixtures()) {
    ;({ status, body } = fixtureResponse('GET', PATH))
  } else {
    const res = await fetchRead(`${apiBase()}${PATH}`, { headers: { accept: 'application/json' } })
    status = res.status
    body = await res.json().catch(() => null)
  }
  const doc = body as Partial<RunsDocument> | null
  if (status >= 400 || !Array.isArray(doc?.runs) || !Array.isArray(doc?.sources)) throw new ApiError(status, PATH, body)
  return doc as RunsDocument
}

/** `enabled: false` asks for nothing: the read walks every source, so only the tab that shows the list makes it. */
export function useRuns({ enabled = true }: { enabled?: boolean } = {}) {
  const { pollInterval } = useLive()
  // Under ['agents'], so the live `agents` events refresh this list too.
  return useQuery({ queryKey: ['agents', 'runs'], queryFn: readRuns, refetchInterval: pollInterval, enabled })
}
