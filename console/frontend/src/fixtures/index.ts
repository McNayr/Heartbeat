/**
 * Fixture mode (`VITE_USE_FIXTURES=1`) in the public kit. The recorded sample
 * data stays private, so only the generic health check answers; every other
 * route is a 404 and the views show their empty states. Run the real backend
 * instead: `scripts/dev.sh`.
 */
import health from './health.json'

export const fixtures: Record<string, unknown> = { health }

export interface FixtureResult {
  status: number
  body: unknown
}

export function resolveFixture(method: string, path: string): FixtureResult {
  const url = new URL(path, 'http://fixtures.local')
  const p = url.pathname.replace(/\/+$/, '')
  const m = method.toUpperCase()
  if (m === 'GET' && p === '/api/health') return { status: 200, body: health }
  if (m === 'POST' && p === '/api/chat') return { status: 503, body: { error: 'orchestrator not configured' } }
  return { status: 404, body: { error: `no fixture for ${m} ${p}` } }
}

/** A `fetch` stand-in backed by the fixtures (for tests and fixture mode). */
export function fixtureFetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url
  const method = init?.method ?? (typeof input === 'object' && 'method' in input ? input.method : 'GET')
  const { status, body } = resolveFixture(method, url)
  return Promise.resolve(
    new Response(JSON.stringify(body), {
      status,
      headers: { 'content-type': 'application/json' },
    }),
  )
}
