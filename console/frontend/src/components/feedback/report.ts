/**
 * What a feedback report is made of: the person's words, the page name, the Console version and the operating
 * system. Nothing else may be added here. The text built here is what the preview shows and what is sent.
 */
import { UNLISTED_PAGES } from '../../lib/paletteItems'
import { NAV_ITEMS } from '../shell/LeftRail'

const DEFAULT_REPO = 'McNayr/Heartbeat'

/** Longer addresses risk being refused by GitHub (more so through its sign-in page). */
export const MAX_URL_LENGTH = 6000
const MAX_TITLE = 80

export const KINDS = [
  { id: 'broken', label: 'Something is broken', prefix: 'Broken', question: 'What happened?' },
  { id: 'idea', label: 'I have an idea', prefix: 'Idea', question: 'What would you like?' },
  { id: 'change', label: 'I want to share a change I made', prefix: 'My change', question: 'What would you like?' },
] as const

export type KindId = (typeof KINDS)[number]['id']

export interface Report {
  title: string
  body: string
}

/** The one setting: `VITE_FEEDBACK_REPO=owner/name` at build time. */
export function feedbackRepo(): string {
  const set = String(import.meta.env.VITE_FEEDBACK_REPO ?? '').trim()
  return /^[A-Za-z0-9-]+\/[A-Za-z0-9._-]+$/.test(set) ? set : DEFAULT_REPO
}

/** Only fixed page names: an address can hold project names, so none of it is ever copied. */
export function pageName(pathname: string): string {
  // The chat's steps have no rail item; they belong to the chat's.
  const page = pathname === '/chat/steps' ? '/chat' : pathname
  return [...NAV_ITEMS, ...UNLISTED_PAGES].find((item) => item.to === page)?.label ?? 'unknown'
}

/** The family only, never the whole browser string. On WSL the browser is on Windows, so this says Windows. */
export function detectOs(userAgent: string): string {
  if (/Windows/.test(userAgent)) return 'Windows'
  if (/Android/.test(userAgent)) return 'Android'
  if (/iPhone|iPad|iPod/.test(userAgent)) return 'iOS'
  if (/Mac OS X|Macintosh/.test(userAgent)) return 'macOS'
  if (/CrOS/.test(userAgent)) return 'ChromeOS'
  if (/Linux/.test(userAgent)) return 'Linux'
  return 'unknown'
}

export function buildReport(input: { kind: KindId; words: string; page: string; version: string; os: string }): Report {
  // A lone half of an emoji cannot be put in an address (encodeURIComponent throws).
  const words = input.words.replace(/\p{Cs}/gu, '\uFFFD').replace(/\r\n?/g, '\n').trim()
  const prefix = KINDS.find((k) => k.id === input.kind)!.prefix
  const first = Array.from(`${prefix}: ${words.split('\n')[0]!.replace(/\s+/g, ' ')}`)
  const title = first.length > MAX_TITLE ? `${first.slice(0, MAX_TITLE - 1).join('')}…` : first.join('')
  const body = `${words}\n\n---\nPage: ${input.page}\nConsole version: ${input.version}\nOperating system: ${input.os}`
  return { title, body }
}

/** Plain `title` and `body` only, so it works with or without issue forms. */
export function issueUrl(repo: string, { title, body }: Report): string {
  return `https://github.com/${repo}/issues/new?title=${encodeURIComponent(title)}&body=${encodeURIComponent(body)}`
}
