/** The background effects' on/off choice, kept in localStorage; on unless the user turned it off. */
import { useSyncExternalStore } from 'react'

export const FX_STORAGE_KEY = 'heartbeat.bgfx'

const listeners = new Set<() => void>()
/** Used only when the browser refuses localStorage. */
let unsaved: boolean | null = null

export function fxEnabled(): boolean {
  if (unsaved !== null) return unsaved
  try {
    return window.localStorage.getItem(FX_STORAGE_KEY) !== 'off'
  } catch {
    return true
  }
}

export function setFxEnabled(on: boolean): void {
  try {
    window.localStorage.setItem(FX_STORAGE_KEY, on ? 'on' : 'off')
    unsaved = null
  } catch {
    unsaved = on
  }
  listeners.forEach((l) => l())
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  window.addEventListener('storage', listener)
  return () => {
    listeners.delete(listener)
    window.removeEventListener('storage', listener)
  }
}

export function useFxEnabled(): boolean {
  return useSyncExternalStore(subscribe, fxEnabled)
}
