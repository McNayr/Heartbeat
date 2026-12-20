/** Chat fixtures in the public kit: none (see ./index.ts). */
import { resolveFixture, type FixtureResult } from '.'

export const CHAT_FIXTURE_NOW = 0
export const chatFixtures: Record<string, unknown> = {}

export function resolveChatFixture(method: string, path: string): FixtureResult {
  return resolveFixture(method, path)
}
