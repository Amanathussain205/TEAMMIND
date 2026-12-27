import { useEffect, useState } from 'react'
import { get, post } from '../api'
import { useAction, useLoad, useRoom } from '../context'
import { fromSource, Paper } from '../Paper'
import { others, TEAMS, vars } from '../teams'
import type { TeamId, TeamRequest } from '../types'

export function Requests({ carry }: { carry: { question: string; team?: TeamId } }) {
  const room = useRoom()
  const { user } = room
  const { busy, run } = useAction()
  const { data: requests, set, error, reload } = useLoad(() => get<TeamRequest[]>('/requests'))
  const [to, setTo] = useState<TeamId>(carry.team ?? others(user.team_id)[0])
  const [question, setQuestion] = useState(carry.question)
  const drafting = requests?.some(r => r.to_team === user.team_id && r.status === 'waiting' && r.draft === null) ?? false

  useEffect(() => { // look again while a draft is being written
    if (!drafting) return
    const timer = setInterval(reload, 3000)
    return () => clearInterval(timer)
  }, [drafting, reload])

  const send = () => run(async () => {
    const sent = await post<TeamRequest>('/requests', { to_team: to, question })
    set([sent, ...(requests ?? [])])
    setQuestion('')
    room.sweep()
    room.toast('Sent. They decide what comes back')
  })
  const replace = (next: TeamRequest) => { set(requests!.map(r => r.id === next.id ? next : r)); room.refreshCounts() }
  return (
    <>
      <h1>Pass a question through the glass</h1>
      <p className="lead">Another team’s documents stay sealed. Someone there reads your question and approves the exact words that come back.</p>
      <form className="pane new" onSubmit={event => { event.preventDefault(); send() }}>
        <div><label htmlFor="team">Team</label><select id="team" name="team" value={to} onChange={event => setTo(event.target.value as TeamId)}>
          {others(user.team_id).map(id => <option key={id} value={id}>{TEAMS[id].name}</option>)}</select></div>
        <div><label htmlFor="request">Question</label><input className="f" id="request" name="question" autoComplete="off" minLength={5} maxLength={500} required value={question} onChange={event => setQuestion(event.target.value)} /></div>
        <button className="btn go" disabled={busy}>Send question</button>
      </form>
      {room.personal && <p className="tail">Your account has its own private space. To see both sides, send a question, then change your team in the menu and answer it as the other team.</p>}
      {error && <p className="problem" role="alert">{error}</p>}
      <div className="list">{requests?.map(r => (
        <section className="pane item" key={r.id}>
          <p className="pass"><b style={vars({ '--t': TEAMS[r.from_team].c })}>{TEAMS[r.from_team].name}</b><s /><b style={vars({ '--t': TEAMS[r.to_team].c })}>{TEAMS[r.to_team].name}</b></p>
          <h2 dir="auto">{r.question}</h2>
          <p className="mut">Asked by {r.asked_by}</p>
          {r.to_team === user.team_id ? <Incoming request={r} onDone={replace} /> : <Outgoing request={r} />}
        </section>))}</div>
    </>
  )
}

function Outgoing({ request: r }: { request: TeamRequest }) {
  const team = TEAMS[r.to_team].name
  if (r.status === 'approved') return <p className="reply" dir="auto"><b>{r.reply}</b><span className="mut sm">Approved by {r.decided_by}, {team}</span></p>
  return <p className="mut after">{r.status === 'declined' ? `${team} declined. Nothing was shared.` : `Waiting for ${team}`}</p>
}

function Incoming({ request: r, onDone }: { request: TeamRequest; onDone: (r: TeamRequest) => void }) {
  const room = useRoom()
  const { busy, run } = useAction()
  const [text, setText] = useState<string | null>(null) // null until the person changes the draft
  const [show, setShow] = useState(false)
  if (r.status !== 'waiting') return <p className="done after">{r.status === 'approved' ? `${r.decided_by} sent: ${r.reply}` : `${r.decided_by} declined this question`}</p>
  const reply = text ?? r.draft?.text ?? ''
  const source = r.draft?.sources[0]
  const decide = (approve: boolean) => run(async () => {
    onDone(await post<TeamRequest>(`/requests/${r.id}/decide`, { approve, reply: approve ? reply : '' }))
    if (approve) { room.sweep(); room.toast('Only that text went through the glass') }
  })
  return (
    <>
      <div className="after">
        <label htmlFor={`reply-${r.id}`}>{r.draft === null ? 'Looking for a draft in your open documents' : r.draft?.text ? 'Drafted from your documents. Only these words will leave the room.' : 'No draft: TeamMind found nothing it may share. Write a reply or decline.'}</label>
        <textarea id={`reply-${r.id}`} dir="auto" maxLength={2000} value={reply} onChange={event => setText(event.target.value)} />
      </div>
      <div className="row">
        <button className="btn go" disabled={busy || !reply.trim()} onClick={() => decide(true)}>Approve and send</button>
        <button className="btn" disabled={busy} onClick={() => decide(false)}>Decline</button>
        {source && <button className="btn" aria-expanded={show} onClick={() => setShow(!show)}>{show ? 'Hide' : 'See'} the source</button>}
      </div>
      {show && source && <div className="proof"><Paper sheet={fromSource(source)} /></div>}
    </>
  )
}
