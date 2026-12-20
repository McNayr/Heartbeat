import { render, type RenderOptions } from '@testing-library/react'
import { QueryClient } from '@tanstack/react-query'
import type { ReactElement, ReactNode } from 'react'
import { MemoryRouter } from 'react-router'
import { vi } from 'vitest'
import { Providers } from '../App'
import { fixtureFetch, resolveFixture, type FixtureResult } from '../fixtures'

export function testQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, refetchInterval: false, staleTime: Infinity, gcTime: 0 },
      mutations: { retry: false },
    },
  })
}

/**
 * Stub `fetch` with the fixture router. `overrides` lets a test replace the
 * response for a given `METHOD /path` (exact pathname match); a function may
 * return a ready `Response` (e.g. `sseStream().response`) or a rejecting promise.
 */
type Override = FixtureResult | ((path: string, init?: RequestInit) => FixtureResult | Response | Promise<Response>)

export function mockFetch(overrides: Record<string, Override> = {}) {
  const calls: Array<{ method: string; url: string; body?: string }> = []
  const fn = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url
    const method = (init?.method ?? 'GET').toUpperCase()
    const pathname = new URL(url, 'http://127.0.0.1').pathname
    calls.push({ method, url, ...(typeof init?.body === 'string' ? { body: init.body } : {}) })
    const key = `${method} ${pathname}`
    const o = overrides[key]
    if (o) {
      const r = typeof o === 'function' ? o(pathname, init) : o
      if (r instanceof Response || r instanceof Promise) return Promise.resolve(r)
      return Promise.resolve(new Response(JSON.stringify(r.body), { status: r.status, headers: { 'content-type': 'application/json' } }))
    }
    return fixtureFetch(url, init)
  })
  vi.stubGlobal('fetch', fn)
  return { fn, calls, resolveFixture }
}

/**
 * A controllable `POST /api/chat/stream` response, written in the backend's wire format
 * (sse-starlette: `event:` + `data:` lines, CRLF separators, `: ping` comments). Pass `respond`
 * as the mockFetch override: like a browser fetch it rejects an already-aborted `init.signal`
 * and errors the body when the signal aborts later.
 */
export function sseStream() {
  const encoder = new TextEncoder()
  const aborted = () => new DOMException('The operation was aborted.', 'AbortError')
  let controller!: ReadableStreamDefaultController<Uint8Array>
  const body = new ReadableStream<Uint8Array>({ start: (c) => void (controller = c) })
  const response = new Response(body, { status: 200, headers: { 'content-type': 'text/event-stream; charset=utf-8' } })
  return {
    response,
    respond: (_path: string, init?: RequestInit): Promise<Response> => {
      const signal = init?.signal
      if (signal?.aborted) return Promise.reject(aborted())
      signal?.addEventListener('abort', () => {
        try {
          controller.error(aborted())
        } catch {
          // the stream already ended
        }
      })
      return Promise.resolve(response)
    },
    send: (event: 'progress' | 'delta' | 'approval' | 'done' | 'error', data: unknown) =>
      controller.enqueue(encoder.encode(`event: ${event}\r\ndata: ${JSON.stringify(data)}\r\n\r\n`)),
    ping: () => controller.enqueue(encoder.encode(`: ping - ${new Date().toISOString()}\r\n\r\n`)),
    close: () => controller.close(),
    fail: (error: unknown) => controller.error(error),
  }
}

export function renderApp(ui: ReactElement, { route = '/map', client, ...opts }: { route?: string; client?: QueryClient } & Omit<RenderOptions, 'wrapper'> = {}) {
  const qc = client ?? testQueryClient()
  const Wrapper = ({ children }: { children: ReactNode }) => (
    <Providers client={qc}>
      <MemoryRouter initialEntries={[route]}>{children}</MemoryRouter>
    </Providers>
  )
  return { ...render(ui, { wrapper: Wrapper, ...opts }), client: qc }
}
