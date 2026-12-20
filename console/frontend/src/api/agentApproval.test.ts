import { afterEach, describe, expect, it, vi } from 'vitest'
import { APPROVAL_CHOICES, APPROVAL_LABELS, postAgentApproval, type ApprovalResult } from './agentApproval'

function answered(over: Partial<ApprovalResult> = {}): ApprovalResult {
  return { ok: true, terminal: 't7', choice: 'once', key: '1', state_after: 'working', error: null, reason: null, offered: ['once', 'session', 'always', 'deny'], ...over }
}

function stubFetch(respond: () => Response | Promise<Response>) {
  const calls: Array<{ url: string; init: RequestInit | undefined }> = []
  const fn = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    calls.push({ url: String(input), init })
    return Promise.resolve(respond())
  })
  vi.stubGlobal('fetch', fn)
  return { fn, calls }
}

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

afterEach(() => vi.unstubAllGlobals())

describe('postAgentApproval', () => {
  it('posts the choice and the expected text as JSON and returns the answer', async () => {
    const { calls } = stubFetch(() => json(200, answered()))
    const outcome = await postAgentApproval('t7', { choice: 'once', expect: 'recursive delete: rm -rf build' })
    expect(outcome).toEqual({ status: 200, result: answered() })
    expect(calls).toHaveLength(1)
    expect(calls[0]!.url).toBe('/api/agents/t7/approval')
    expect(calls[0]!.init?.method).toBe('POST')
    expect(new Headers(calls[0]!.init?.headers).get('content-type')).toBe('application/json')
    expect(JSON.parse(String(calls[0]!.init?.body))).toEqual({ choice: 'once', expect: 'recursive delete: rm -rf build' })
  })

  it('leaves out an empty expected text and encodes the terminal id', async () => {
    const { calls } = stubFetch(() => json(200, answered({ terminal: 'w1:p1' })))
    await postAgentApproval('w1:p1', { choice: 'deny', expect: '   ' })
    await postAgentApproval('w1:p1', { choice: 'deny' })
    expect(calls.map((c) => c.url)).toEqual(['/api/agents/w1%3Ap1/approval', '/api/agents/w1%3Ap1/approval'])
    expect(calls.map((c) => JSON.parse(String(c.init?.body)))).toEqual([{ choice: 'deny' }, { choice: 'deny' }])
  })

  it('uses VITE_API_BASE', async () => {
    vi.stubEnv('VITE_API_BASE', 'http://127.0.0.1:9999/')
    const { calls } = stubFetch(() => json(200, answered()))
    await postAgentApproval('t7', { choice: 'session' })
    expect(calls[0]!.url).toBe('http://127.0.0.1:9999/api/agents/t7/approval')
  })

  it('returns a refusal with its status instead of throwing', async () => {
    const refused = answered({ ok: false, key: null, state_after: null, reason: 'not_offered', error: "'always' is not offered", offered: ['once', 'session', 'deny'] })
    stubFetch(() => json(409, refused))
    expect(await postAgentApproval('t7', { choice: 'always' })).toEqual({ status: 409, result: refused })
  })

  it('turns an answer without a result into a failed result', async () => {
    stubFetch(() => new Response('upstream connect error', { status: 502 }))
    const outcome = await postAgentApproval('t7', { choice: 'once' })
    expect(outcome.status).toBe(502)
    expect(outcome.result).toMatchObject({ ok: false, terminal: 't7', choice: 'once', key: null, error: 'upstream connect error' })

    stubFetch(() => json(500, { error: 'Internal Server Error' }))
    expect((await postAgentApproval('t7', { choice: 'once' })).result).toMatchObject({ ok: false, error: 'Internal Server Error' })

    stubFetch(() => new Response(null, { status: 504 }))
    expect((await postAgentApproval('t7', { choice: 'once' })).result).toMatchObject({ ok: false, error: 'HTTP 504' })
  })

  it('rejects when the backend cannot be reached', async () => {
    vi.stubGlobal('fetch', vi.fn(() => Promise.reject(new TypeError('Failed to fetch'))))
    await expect(postAgentApproval('t7', { choice: 'once' })).rejects.toThrow('Failed to fetch')
  })

  it('sends nothing in fixture mode', async () => {
    vi.stubEnv('VITE_USE_FIXTURES', '1')
    const { fn } = stubFetch(() => json(200, answered()))
    const outcome = await postAgentApproval('t7', { choice: 'once' })
    expect(fn).not.toHaveBeenCalled()
    expect(outcome.status).toBe(404)
    expect(outcome.result.ok).toBe(false)
    expect(outcome.result.error).toMatch(/no fixture/)
  })

  it('offers the four choices with the Console labels', () => {
    expect(APPROVAL_CHOICES).toEqual(['once', 'session', 'always', 'deny'])
    expect(APPROVAL_CHOICES.map((c) => APPROVAL_LABELS[c])).toEqual(['Approve once', 'Approve for this session', 'Always allow', 'Deny'])
  })
})
