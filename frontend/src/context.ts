import { createContext, useContext, useEffect, useRef, useState } from 'react'
import { ApiError } from './api'
import type { TeamId, User } from './types'

export type View = 'ask' | 'compare' | 'time' | 'docs' | 'gaps' | 'requests' | 'profile'

/** What every page can use. */
export interface Room {
  user: User
  demo: boolean
  toast: (text: string) => void
  /** The light that crosses the room while TeamMind searches. */
  sweep: () => void
  /** The light that stops at the other teams' glass. */
  hitWalls: () => void
  go: (view: View) => void
  /** Opens a new request, with the question filled in. */
  askTeam: (question: string, team?: TeamId) => void
  refreshCounts: () => void
}

export const RoomContext = createContext<Room | null>(null)
export const useRoom = () => useContext(RoomContext)!

export const messageOf = (error: unknown) =>
  error instanceof ApiError ? error.message : 'Something went wrong. Please try again.'

/** Loads something once when a page opens. `set` changes it afterwards. */
export function useLoad<T>(load: () => Promise<T>) {
  const [data, set] = useState<T | null>(null)
  const [error, setError] = useState('')
  const first = useRef(load)
  const reload = useRef(() => first.current().then(value => { set(value); setError('') }, e => setError(messageOf(e))))
  useEffect(() => { reload.current() }, [])
  return { data, set, error, reload: reload.current }
}

/** Runs one action at a time; `busy` is true while it runs, and a failure becomes a short message. */
export function useAction() {
  const { toast } = useRoom()
  const [busy, setBusy] = useState(false)
  const run = async (action: () => Promise<void>) => {
    if (busy) return
    setBusy(true)
    try { await action() } catch (error) { toast(messageOf(error)) } finally { setBusy(false) }
  }
  return { busy, run }
}
