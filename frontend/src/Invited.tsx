import { useEffect, useState } from 'react'
import { get } from './api'
import { Box } from './Dialogs'
import { TEAMS } from './teams'
import type { UnusableInvitation } from './types'

// Which notices this browser has shown already, so that nobody sees the same one at every login.
const SEEN = 'teammind-invitations-seen'
const seen = (): string[] => { try { return JSON.parse(localStorage.getItem(SEEN) ?? '[]') } catch { return [] } }

/** Says once why an invitation did not work: this email already belongs to another organization. */
export function Invited({ mine }: { mine: string | null }) {
  const [waiting, setWaiting] = useState<UnusableInvitation[]>([])
  useEffect(() => {
    get<UnusableInvitation[]>('/people/invited').then(all => setWaiting(all.filter(i => !seen().includes(i.id))), () => {})
  }, [])
  if (!waiting.length) return null
  const close = () => {
    try { localStorage.setItem(SEEN, JSON.stringify([...waiting.map(i => i.id), ...seen()].slice(0, 50))) } catch { /* private window: shown again next time */ }
    setWaiting([])
  }
  return (
    <Box title="You have an invitation you can’t use here" onSubmit={() => {}} onClose={close}>
      {waiting.map(i => <p key={i.id} dir="auto"><b>{i.invited_by}</b> invited you to the {TEAMS[i.team_id].name} team of <b>{i.organization}</b>.</p>)}
      <p>Your email address already belongs to {mine ?? 'another organization'}, and one address can belong to only one organization. That is why you are in your usual team.</p>
      <p>To join, ask for an invitation to a different email address of yours.</p>
      <div className="row"><button className="btn go">OK</button></div>
    </Box>
  )
}
