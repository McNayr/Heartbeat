/** GET /api/questions and POST /api/questions/{id}/answer (backend questions.py). */
import { useQuery } from '@tanstack/react-query'
import { ApiError, apiBase, fetchRead } from '../../api/client'
import { isNoAnswer, NO_ANSWER, RESTARTING } from '../../lib/noAnswer'

export interface Slot {
  /** '' for a single question, 'Q1', 'Q2', … in a set */
  slot: string
  heading: string | null
  text: string
  options: { value: string; label: string }[]
  suggest: string | null
  until: string | null
  answer: string
  /** why nothing can be saved to this question of a set, null when it can */
  fault: string | null
  /** the question and answer as shown: unchanged by another question's answer */
  stamp: string
}

export interface Question {
  id: string
  title: string
  /** null when the note's name may not be shown */
  path: string | null
  priority: string
  due: string | null
  writable: boolean
  reason: string | null
  message: string | null
  version: string
  /** a set's words before its first question */
  intro: string | null
  slots: Slot[]
}

export interface Questions {
  /** false: the vault was not read, which is not the same as no questions */
  available: boolean
  reason: string | null
  set_up: boolean
  partial: string | null
  writable: boolean
  write_message: string | null
  vault: string | null
  questions: Question[]
}

export const questionsKey = ['questions']

async function read(): Promise<Questions> {
  const path = '/api/questions'
  const res = await fetchRead(apiBase() + path, { headers: { accept: 'application/json' } })
  const body = (await res.json().catch(() => null)) as Questions | null
  if (!res.ok || !Array.isArray(body?.questions)) throw new ApiError(res.status, path, body)
  return body
}

export const useQuestions = () => useQuery({ queryKey: questionsKey, queryFn: read, refetchInterval: 15_000 })

const UNCONFIRMED = 'The answer could not be confirmed. Open the note and check it.'

/** `current` and `version` come with a conflict: what the note holds now; `seen` is its stamp in a set. */
export class AnswerRefused extends Error {
  current: string | undefined
  version: string | undefined
  seen: string | undefined
  constructor(message: string, current?: string, version?: string, seen?: string) {
    super(message)
    this.current = current
    this.version = version
    this.seen = seen
  }
}

/** Throws an Error whose message may be shown. Never retried by itself. */
export async function saveAnswer(id: string, body: { slot: string; text: string; version: string; replace: boolean; seen?: string }): Promise<{ marked: boolean }> {
  let res: Response
  let found: { ok?: boolean; marked?: boolean; message?: string; current?: string; version?: string; seen?: string } | null
  try {
    res = await fetch(`${apiBase()}/api/questions/${encodeURIComponent(id)}/answer`, {
      method: 'POST',
      headers: { accept: 'application/json', 'content-type': 'application/json' },
      body: JSON.stringify(body),
    })
    found = await res.json()
  } catch (e) {
    throw new Error(isNoAnswer(e) ? `${NO_ANSWER} ${RESTARTING} ${UNCONFIRMED}` : UNCONFIRMED)
  }
  if (res.status === 403) throw new Error('Only the Console page can save an answer.')
  if (!res.ok || found?.ok !== true) throw new AnswerRefused(found?.message ?? UNCONFIRMED, found?.current, found?.version, found?.seen)
  return { marked: found.marked !== false }
}
