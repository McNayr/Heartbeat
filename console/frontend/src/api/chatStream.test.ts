import { describe, expect, it, vi } from 'vitest'
import { ApiError } from './client'
import { answerChatApproval, ChatStreamError, ChatStreamUnavailable, streamChat, type ChatApproval, type ChatStreamUpdate } from './chatStream'

// Wire bytes captured from the backend's POST /api/chat/stream (sse-starlette: CRLF separators, raw
// UTF-8 JSON), plus one of its keep-alive ping comments.
const WIRE =
  'event: progress\r\ndata: {"tool":"terminal","preview":"git status — ✓ ünïcode"}\r\n\r\n' +
  ': ping - 2026-11-12 19:55:01.123456+00:00\r\n\r\n' +
  'event: delta\r\ndata: {"text":"Resume **heartbeat-console**\\nfirst."}\r\n\r\n' +
  'event: done\r\ndata: {"reply":"Resume **heartbeat-console**\\nfirst.","session_id":"console-abc"}\r\n\r\n'

const encode = (s: string) => new TextEncoder().encode(s)

function sseResponse(chunks: Uint8Array[], { fail }: { fail?: Error } = {}) {
  const body = new ReadableStream<Uint8Array>({
    start(c) {
      for (const chunk of chunks) c.enqueue(chunk)
      if (fail) c.error(fail)
      else c.close()
    },
  })
  return new Response(body, { status: 200, headers: { 'content-type': 'text/event-stream; charset=utf-8' } })
}

const noop = () => {}

describe('streamChat (POST /api/chat/stream)', () => {
  it('reports progress and reply deltas, then resolves with done, wherever the network splits the bytes', async () => {
    const bytes = encode(WIRE)
    for (let cut = 0; cut <= bytes.length; cut++) {
      vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(sseResponse([bytes.slice(0, cut), bytes.slice(cut)]))))
      const updates: ChatStreamUpdate[] = []
      const res = await streamChat({ message: 'what first?' }, (u) => updates.push(u))
      expect(res, `split at byte ${cut}`).toEqual({ reply: 'Resume **heartbeat-console**\nfirst.', session_id: 'console-abc' })
      expect(updates, `split at byte ${cut}`).toEqual([
        { kind: 'progress', progress: { tool: 'terminal', preview: 'git status — ✓ ünïcode' } },
        { kind: 'delta', text: 'Resume **heartbeat-console**\nfirst.' },
      ])
    }
  })

  it('posts the chat request as JSON to /api/chat/stream under VITE_API_BASE', async () => {
    vi.stubEnv('VITE_API_BASE', 'http://127.0.0.1:8787/')
    const fetchSpy = vi.fn((_url: RequestInfo | URL, _init?: RequestInit) =>
      Promise.resolve(sseResponse([encode('event: done\r\ndata: {"reply":"ok","session_id":"s1"}\r\n\r\n')])),
    )
    vi.stubGlobal('fetch', fetchSpy)
    await streamChat({ message: 'and 3?', session_id: 's1' }, noop)
    const [url, init] = fetchSpy.mock.calls[0]!
    expect(url).toBe('http://127.0.0.1:8787/api/chat/stream')
    expect(init?.method).toBe('POST')
    expect(JSON.parse(String(init?.body))).toEqual({ message: 'and 3?', session_id: 's1' })
  })

  it('rejects with the error event text once the stream has started', async () => {
    const wire = 'event: progress\r\ndata: {"tool":"terminal","preview":"pytest -q"}\r\n\r\nevent: error\r\ndata: {"error":"orchestrator turn exceeded the 600 s timeout"}\r\n\r\n'
    vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(sseResponse([encode(wire)]))))
    const failure = streamChat({ message: 'run the tests' }, noop)
    await expect(failure).rejects.toBeInstanceOf(ChatStreamError)
    await expect(failure).rejects.toThrow('orchestrator turn exceeded the 600 s timeout')
  })

  it.each([
    ['the endpoint is missing (older backend)', () => Promise.resolve(new Response('{"detail":"Not Found"}', { status: 404 }))],
    ['the network fails', () => Promise.reject(new TypeError('Failed to fetch'))],
    ['the connection drops before any event', () => Promise.resolve(sseResponse([encode(': ping - x\r\n\r\n')], { fail: new TypeError('network error') }))],
  ])('signals ChatStreamUnavailable (caller falls back to POST /api/chat) when %s', async (_label, respond) => {
    vi.stubGlobal('fetch', vi.fn(respond))
    await expect(streamChat({ message: 'hi' }, noop)).rejects.toBeInstanceOf(ChatStreamUnavailable)
  })

  it('fails without falling back when the stream ends mid-turn without done', async () => {
    const wire = 'event: progress\r\ndata: {"tool":"kanban_create","preview":"C4"}\r\n\r\n'
    vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(sseResponse([encode(wire)]))))
    await expect(streamChat({ message: 'create the card' }, noop)).rejects.toBeInstanceOf(ChatStreamError)
  })
})

// The approval event as the backend relays a session-authority prompt (see backend tests/test_chat_stream.py).
const APPROVAL_EVENT: ChatApproval = {
  run_id: 'chatcmpl-7',
  command: 'rm -rf /srv/old',
  description: 'delete in root path',
  choices: ['once', 'deny'],
  pattern_key: null,
  request_id: '9d1e7c3b2a6f4e8d',
  execution_generation: 3,
  timeout_s: 300,
}

describe('approvals (event: approval, POST /api/chat/approval)', () => {
  it('reports an approval event with what it takes to answer it', async () => {
    const wire =
      'event: progress\r\ndata: {"tool":"approval","preview":"rm -rf /srv/old (waiting for approval)"}\r\n\r\n' +
      `event: approval\r\ndata: ${JSON.stringify(APPROVAL_EVENT)}\r\n\r\n` +
      'event: done\r\ndata: {"reply":"Deleted.","session_id":"console-abc"}\r\n\r\n'
    vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(sseResponse([encode(wire)]))))
    const updates: ChatStreamUpdate[] = []
    await streamChat({ message: 'clean up /srv' }, (u) => updates.push(u))
    expect(updates).toEqual([
      { kind: 'progress', progress: { tool: 'approval', preview: 'rm -rf /srv/old (waiting for approval)' } },
      { kind: 'approval', approval: APPROVAL_EVENT },
    ])
  })

  it('keeps only the four answers the approval endpoint takes and tolerates missing fields', async () => {
    const wire =
      'event: approval\r\ndata: {"run_id":"chatcmpl-1","command":"rm -rf build/","choices":["once","view","always","deny"]}\r\n\r\n' +
      'event: done\r\ndata: {"reply":"ok","session_id":"s"}\r\n\r\n'
    vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(sseResponse([encode(wire)]))))
    const updates: ChatStreamUpdate[] = []
    await streamChat({ message: 'clean' }, (u) => updates.push(u))
    expect(updates).toEqual([
      {
        kind: 'approval',
        approval: {
          run_id: 'chatcmpl-1',
          command: 'rm -rf build/',
          description: '',
          choices: ['once', 'always', 'deny'],
          pattern_key: null,
          request_id: null,
          execution_generation: null,
          timeout_s: null,
        },
      },
    ])
  })

  it('posts the choice with the prompt ids of the approval to /api/chat/approval', async () => {
    vi.stubEnv('VITE_API_BASE', 'http://127.0.0.1:8787/')
    const fetchSpy = vi.fn((_url: RequestInfo | URL, _init?: RequestInit) =>
      Promise.resolve(new Response('{"run_id":"chatcmpl-7","choice":"once","resolved":true}', { status: 200 })),
    )
    vi.stubGlobal('fetch', fetchSpy)
    const result = await answerChatApproval(APPROVAL_EVENT, 'once')
    expect(result).toEqual({ run_id: 'chatcmpl-7', choice: 'once', resolved: true })
    const [url, init] = fetchSpy.mock.calls[0]!
    expect(url).toBe('http://127.0.0.1:8787/api/chat/approval')
    expect(init?.method).toBe('POST')
    expect(JSON.parse(String(init?.body))).toEqual({ run_id: 'chatcmpl-7', choice: 'once', request_id: '9d1e7c3b2a6f4e8d', execution_generation: 3 })
  })

  it('sends only run_id and choice when the approval carried no prompt ids', async () => {
    const fetchSpy = vi.fn((_url: RequestInfo | URL, _init?: RequestInit) =>
      Promise.resolve(new Response('{"run_id":"chatcmpl-1","choice":"deny","resolved":true}', { status: 200 })),
    )
    vi.stubGlobal('fetch', fetchSpy)
    await answerChatApproval({ ...APPROVAL_EVENT, run_id: 'chatcmpl-1', request_id: null, execution_generation: null }, 'deny')
    expect(JSON.parse(String(fetchSpy.mock.calls[0]![1]?.body))).toEqual({ run_id: 'chatcmpl-1', choice: 'deny' })
  })

  it('rejects with the backend error when the approval is no longer pending', async () => {
    vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(new Response('{"error":"no pending approval (already answered or expired)"}', { status: 409 }))))
    const failure = answerChatApproval(APPROVAL_EVENT, 'once')
    await expect(failure).rejects.toBeInstanceOf(ApiError)
    await expect(failure).rejects.toMatchObject({ status: 409, body: { error: 'no pending approval (already answered or expired)' } })
  })
})
