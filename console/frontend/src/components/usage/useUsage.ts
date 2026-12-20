import { useQuery } from '@tanstack/react-query'
import { api } from '../../api/client'
import { useLive } from '../../state/live'

export const qkUsage = (days: number) => ['usage', days] as const

/** The backend caches /api/usage for 30 s; polling faster than that only repeats cached payloads. */
export function useUsage(days: number) {
  const { pollInterval } = useLive()
  return useQuery({
    queryKey: qkUsage(days),
    queryFn: () => api.usage(days),
    refetchInterval: Math.max(30_000, pollInterval * 6),
    staleTime: 30_000,
    retry: 1,
  })
}
