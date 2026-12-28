export type TeamId = 'dev' | 'sales' | 'social'

export type Role = 'member' | 'lead'

export interface User { user_id: string; name: string; team_id: TeamId; role: Role; is_admin: boolean; organization: string | null }

/** Someone whose email is proven but who has no account yet. */
export interface Welcome {
  /** Empty after a code by email: then the person is asked. */
  name: string
  email: string
  /** False for an address that may have another owner by now. */
  can_be_invited: boolean
  invitations: { id: string; organization: string; invited_by: string; team_id: TeamId; role: Role }[]
}

/** Another organization invited this email, but it already has this account. */
export interface UnusableInvitation { id: string; organization: string; invited_by: string; team_id: TeamId }

export interface Person { user_id: string; name: string; email: string; team_id: TeamId; role: Role; is_admin: boolean }
export interface People {
  organization: string
  people: Person[]
  /** Only an admin gets these. */
  invitations: { id: string; email: string; team_id: TeamId; role: Role; expires_on: string }[]
}

/** One line of the change history. */
export interface Change { id: number; at: string; who: string; what: string; team_only: boolean }

export interface Source {
  number: number
  source: string
  document_title: string
  cited: boolean
  confidential: boolean
  illustrative: boolean
  quote: string
  passage: string
  passage_section: string
}

export interface Trace { query: string; collections: string[]; candidates: number; found: number; kept: number; documents: string[] }

export interface Answer {
  question: string
  answer: string
  answered: boolean
  fallback_reason: string | null
  sources: Source[]
  trace: Trace | null
  next_questions?: string[]
}

/** One question on the screen. `result` is missing while the answer is still being written. */
export interface Message {
  key: number
  question: string
  id?: number
  step?: 'understand' | 'search' | 'read'
  /** Titles of the documents being read right now. */
  reading?: string[]
  text: string
  result?: Answer
  rating?: 'up' | 'down' | null
  error?: string
  limited?: boolean // the daily limit is reached, so asking again cannot help
}

export type StreamEvent =
  | { type: 'step'; step: 'understand' | 'search' | 'read'; documents?: string[] }
  | { type: 'text'; text: string }
  | { type: 'done'; chat_id: number; message_id: number; result: Answer }
  | { type: 'error'; message: string }

export interface ChatSummary { id: number; title: string; updated_at: string }

/** A value with the sentence that proves it. */
export interface Proof {
  value: string
  quote: string
  document_title: string
  section: string
  date: string
  writer: string
  superseded: boolean
}

export interface Comparison { subject: string; questions: string[]; documents: number; rows: { item: string; cells: (Proof | null)[] }[] }
export interface Topic { title: string; note: string; points: (Proof & { when: string })[] }
export interface Conflict { key: string; topic: string; first: Proof; second: Proof; decided: { decision: 'first' | 'second' | 'both'; by: string } | null }
export interface DocumentItem { source: string; title: string; date: string; writer: string; superseded: boolean; shared: boolean; uploaded: boolean
  /** This person may change or delete it. */
  mine: boolean }
export interface DocumentText { title: string; date: string; writer: string; superseded: boolean; sections: { heading: string; text: string }[] }
export interface Gap { id: number; question: string; times: number; status: 'open' | 'assigned' | 'dismissed' | 'answered'; assignee: string | null }

export interface TeamRequest {
  id: number
  from_team: TeamId
  to_team: TeamId
  asked_by: string
  question: string
  status: 'waiting' | 'approved' | 'declined'
  reply: string | null
  decided_by: string | null
  /** This person may delete it. */
  deletable: boolean
  /** Confidential passages the reply may give away. Nothing was sent yet. */
  warning?: string[]
  /** Only for the asked team. null means the draft is still being written. */
  draft?: { text: string; sources: Source[] } | null
}

export interface ProfilePoint { text: string; document: string }
export interface TeamProfile { tone: ProfilePoint[]; preferences: ProfilePoint[]; key_terms: { term: string; meaning: string }[] }
/** One line of a team profile. A key term has `term` and `meaning`, the others have `text`. */
export interface LivePoint { text?: string; term?: string; meaning?: string; document: string; quote: string }
export interface ProfileVersion { version: number; status: 'draft' | 'approved' | 'replaced'; created_by: string; approved_by: string | null; at: string }
export interface ProfileContent extends ProfileVersion { content: Record<string, LivePoint[]> }
export interface LiveProfile { approved: ProfileContent | null; draft: ProfileContent | null; versions: ProfileVersion[]
  /** Section ID to its heading, in reading order. */
  sections: Record<string, string>
  in_answers: boolean }
export interface Preference { id: number; text: string }
