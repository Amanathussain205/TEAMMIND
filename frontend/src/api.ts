import type { StreamEvent, TeamId, User } from './types'

/** An error whose message can be shown to the user. */
export class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message) }
}

// The login lasts until the browser tab is closed.
const TOKEN = 'teammind-token'
let onSignedOut = () => {}
export const session = {
  get token() { return sessionStorage.getItem(TOKEN) },
  set(token: string) { sessionStorage.setItem(TOKEN, token) },
  clear() { sessionStorage.removeItem(TOKEN) },
  /** Called when the server no longer accepts the login. */
  onEnd(handler: () => void) { onSignedOut = handler },
}

async function send(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers)
  if (session.token) headers.set('Authorization', `Bearer ${session.token}`)
  let response: Response
  try {
    response = await fetch(path, { ...init, headers })
  } catch (error) {
    if (init.signal?.aborted) throw error
    throw new ApiError('TeamMind cannot be reached. Check your connection and try again.', 0)
  }
  if (response.ok) return response
  // A wrong password on the sign-in page is not the end of a visit.
  if (response.status === 401 && session.token && path !== '/auth/login') { session.clear(); onSignedOut() }
  const body = await response.json().catch(() => null)
  const detail = typeof body?.detail === 'string' ? body.detail
    : response.status === 422 ? 'Please check what you entered.' : 'Something went wrong. Please try again.'
  throw new ApiError(detail, response.status)
}

const asJson = (body: unknown): RequestInit =>
  ({ method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })

export const get = async <T>(path: string): Promise<T> => (await send(path)).json()
export const post = async <T>(path: string, body?: unknown): Promise<T> => {
  const response = await send(path, body instanceof FormData ? { method: 'POST', body } : body === undefined ? { method: 'POST' } : asJson(body))
  return response.status === 204 ? (undefined as T) : response.json()
}
export const change = async (path: string, body: unknown) => { await send(path, { ...asJson(body), method: 'PATCH' }) }
export const remove = async (path: string) => { await send(path, { method: 'DELETE' }) }

export async function passwordLogin(username: string, password: string): Promise<User> {
  const response = await send('/auth/login', { method: 'POST', body: new URLSearchParams({ username, password }) })
  const body = await response.json()
  session.set(body.access_token)
  return body.user
}

export interface NewAccount { name: string; email: string; password: string; team_id: TeamId }

/** Emails a code. `verifyCode` needs the ID; `sent` is false when no mail account is connected (this PC). */
export const signUp = (account: NewAccount) => post<{ signup_id: string; sent: boolean }>('/auth/signup', account)

export async function verifyCode(signupId: string, code: string): Promise<User> {
  const body = await post<{ access_token: string; user: User }>('/auth/signup/verify', { signup_id: signupId, code })
  session.set(body.access_token)
  return body.user
}

/** After Google: the user, or only a name when a new person must choose a team first. */
export async function googleLogin(team?: TeamId): Promise<{ user?: User; name?: string }> {
  const body = await post<{ access_token?: string; user?: User; name?: string }>('/auth/google', { team_id: team ?? null })
  if (body.access_token) session.set(body.access_token)
  return body
}

/** Moves the account to another team; the server gives a new login for it. */
export async function changeTeam(team: TeamId): Promise<User> {
  const body = await post<{ access_token: string; user: User }>('/auth/team', { team_id: team })
  session.set(body.access_token)
  return body.user
}

/** Turns arriving bytes into complete lines; a line can be split over several network packets. */
export async function* readLines(stream: ReadableStream<Uint8Array>): AsyncGenerator<string> {
  const reader = stream.getReader()
  const decoder = new TextDecoder()
  let rest = ''
  while (true) {
    const { done, value } = await reader.read()
    rest += decoder.decode(value, { stream: !done })
    const lines = rest.split('\n')
    rest = lines.pop()!
    for (const line of lines) if (line.trim()) yield line
    if (done) break
  }
  if (rest.trim()) yield rest
}

export async function* askQuestion(question: string, chatId: number | null, signal: AbortSignal): AsyncGenerator<StreamEvent> {
  const response = await send('/chat/stream', { ...asJson({ question, chat_id: chatId }), signal })
  for await (const line of readLines(response.body!)) yield JSON.parse(line) as StreamEvent
}

export async function downloadWord(messageId: number) {
  const blob = await (await send(`/messages/${messageId}/docx`)).blob()
  const link = document.createElement('a')
  link.href = URL.createObjectURL(blob)
  link.download = `teammind-${messageId}.docx`
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 1000)
}
