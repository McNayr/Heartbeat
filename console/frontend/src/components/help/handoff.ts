/**
 * How a request leaves the Help page: into the ask drawer, where only Send sends it, or, without chat, onto the
 * clipboard. Nothing here sends anything.
 */
import { useHealth } from '../../api/queries'
import { openAsk } from '../ask/askStore'
import { useChatState } from '../chat/chatState'

/** The drawer's rule for "not set up", and also no chat when the Console's server cannot be asked. */
export function useChatAvailable(): boolean {
  const chat = useChatState()
  const health = useHealth()
  const ready = health.data?.sources.orchestrator
  if (health.isError && !health.data) return false
  return !(ready === false || (chat.refused != null && !(ready === true && health.dataUpdatedAt > chat.refused.at)))
}

/** The drawer takes a ready-written message only with the item it is about: here, the card, by its title. */
export const askFor = (title: string, draft: string): void => openAsk({ about: { title, link: '/help' }, draft })

/** False when the browser will not copy (blocked, or a page served without https from another computer). */
export async function copyText(text: string): Promise<boolean> {
  try {
    await window.navigator.clipboard.writeText(text)
    return true
  } catch {
    return false
  }
}
