import { createContext, useContext, useEffect, useRef, useState } from 'react'
import { ApiError } from './api'
import type { Question } from './Dialogs'
import type { ReadRequest } from './Reader'
import type { ChatSummary, TeamId, User } from './types'

export type View = 'ask' | 'compare' | 'time' | 'docs' | 'gaps' | 'requests' | 'people' | 'profile'

/** What every page can use. */
export interface Room {
  user: User
  /** An account on the public site: an organization with only its own documents. */
  personal: boolean
  toast: (text: string) => void
  /** The light that crosses the room while TeamMind searches. */
  sweep: () => void
  /** The light that stops at the other teams' glass. */
  hitWalls: () => void
  go: (view: View) => void
  /** Opens a new request, with the question filled in. */
  askTeam: (question: string, team?: TeamId) => void
  refreshCounts: () => void
  /** What waits for this team, shown in the menu and on the start page. */
  counts: { gaps: number; requests: number; conflicts: number }
  /** Opens a whole document, at the sentence behind an answer. */
  read: (request: ReadRequest) => void
  /** Asks a question from anywhere, in the chat that is open. */
  ask: (question: string) => void
  chats: ChatSummary[]
  refreshChats: () => void
  openChat: (id: number) => void
  newChat: () => void
  forgetChat: (id: number) => void
  /** Asks "are you sure?" before something that cannot be undone. */
  confirm: (question: Question) => void
  /** Shows the room again after the login changed: another team, role or organization name. */
  become: (user: User) => void
  /** Ends the visit, with a message on the opening page. */
  leave: (note?: string) => void
}

export const RoomContext = createContext<Room | null>(null)
export const useRoom = () => useContext(RoomContext)!

export const messageOf = (error: unknown) =>
  error instanceof ApiError ? error.message : 'Something went wrong. Please try again.'

/** How many of the day's questions an analysis counts as (INSIGHT_COST on the server). */
export const ANALYSIS_COST = 5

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
