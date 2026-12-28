import { useEffect, useState } from 'react'
import { get, post, remove } from '../api'
import { useAction, useLoad, useRoom } from '../context'
import { Box } from '../Dialogs'
import { Loading } from '../Loading'
import { fromSource, Paper } from '../Paper'
import { direction } from '../markdown'
import { others, TEAMS, vars } from '../teams'
import type { People, TeamId, TeamRequest } from '../types'

export function Requests({ carry }: { carry: { question: string; team?: TeamId } }) {
  const room = useRoom()
  const { user } = room
  const { busy, run } = useAction()
  const { data: requests, set, error, reload } = useLoad(() => get<TeamRequest[]>('/requests'))
  const [to, setTo] = useState<TeamId>(carry.team ?? others(user.team_id)[0])
  const [question, setQuestion] = useState(carry.question)
  const { data: everyone } = useLoad(() => room.personal ? get<People>('/people') : Promise.resolve(null))
  const leaderless = everyone && !everyone.people.some(p => p.team_id === to && p.role === 'lead')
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
      <p className="lead">Another team’s documents stay sealed. The team lead there reads your question and approves the exact words that come back.</p>
      <form className="pane new" onSubmit={event => { event.preventDefault(); send() }}>
        <div><label htmlFor="team">Team</label><select id="team" name="team" value={to} onChange={event => setTo(event.target.value as TeamId)}>
          {others(user.team_id).map(id => <option key={id} value={id}>{TEAMS[id].name}</option>)}</select></div>
        <div><label htmlFor="request">Question</label><input className="f" id="request" name="question" autoComplete="off" minLength={5} maxLength={500} required value={question} onChange={event => setQuestion(event.target.value)} /></div>
        <button className="btn go" disabled={busy}>Send question</button>
      </form>
      {leaderless && <p className="problem">{TEAMS[to].name} has no team lead yet, so nobody can answer. An admin can choose one on the People page.</p>}
      {!requests && !error && <Loading />}
      {error && <p className="problem" role="alert">{error}</p>}
      <div className="list">{requests?.map(r => (
        <section className="pane item" key={r.id}>
          <p className="pass"><b style={vars({ '--t': TEAMS[r.from_team].c })}>{TEAMS[r.from_team].name}</b><s /><b style={vars({ '--t': TEAMS[r.to_team].c })}>{TEAMS[r.to_team].name}</b></p>
          <h2 dir={direction(r.question)}>{r.question}</h2>
          <p className="mut">Asked by {r.asked_by}</p>
          {r.to_team === user.team_id ? <Incoming request={r} onDone={replace} /> : <Outgoing request={r} />}
          {r.deletable && <button className="link" disabled={busy} aria-label={`Delete the question: ${r.question}`} onClick={() => room.confirm({
            title: 'Delete this question?', text: 'It disappears for both teams. The change history of your team keeps a line about it.', action: 'Delete question',
            onYes: () => { run(async () => { await remove(`/requests/${r.id}`); set(requests.filter(x => x.id !== r.id)); room.refreshCounts() }) },
          })}>Delete</button>}
        </section>))}</div>
    </>
  )
}

function Outgoing({ request: r }: { request: TeamRequest }) {
  const team = TEAMS[r.to_team].name
  if (r.status === 'approved') return <p className="reply" dir={direction(r.reply ?? '')}><b>{r.reply}</b><span className="mut sm">Approved by {r.decided_by}, {team}</span></p>
  return <p className="mut after">{r.status === 'declined' ? `${team} declined. Nothing was shared.` : `Waiting for ${team}`}</p>
}

function Incoming({ request: r, onDone }: { request: TeamRequest; onDone: (r: TeamRequest) => void }) {
  const room = useRoom()
  const { busy, run } = useAction()
  const [text, setText] = useState<string | null>(null) // null until the person changes the draft
  const [show, setShow] = useState(false)
  const [warning, setWarning] = useState<string[] | null>(null)
  const lead = room.user.role === 'lead'
  if (r.status !== 'waiting') return <p className="done after">{r.status === 'approved' ? `${r.decided_by} sent: ${r.reply}` : `${r.decided_by} declined this question`}</p>
  const reply = text ?? r.draft?.text ?? ''
  const source = r.draft?.sources[0]
  const decide = (approve: boolean, despiteWarning = false) => run(async () => {
    const next = await post<TeamRequest>(`/requests/${r.id}/decide`, { approve, reply: approve ? reply : '', despite_warning: despiteWarning })
    if (next.warning) return setWarning(next.warning)
    onDone(next)
    if (approve) { room.sweep(); room.toast('Only that text went through the glass') }
  })
  return (
    <>
      <div className="after">
        <label htmlFor={`reply-${r.id}`}>{r.draft === null ? 'Looking for a draft in your open documents' : r.draft?.text ? 'Drafted from your documents. Only these words will leave the room.' : 'No draft: TeamMind found nothing it may share. Write a reply or decline.'}</label>
        <textarea id={`reply-${r.id}`} dir="auto" maxLength={2000} readOnly={!lead} value={reply} onChange={event => setText(event.target.value)} />
      </div>
      <div className="row">
        {lead ? <>
          <button className="btn go" disabled={busy || !reply.trim()} onClick={() => decide(true)}>{busy ? 'Checking for secrets' : 'Approve and send'}</button>
          <button className="btn" disabled={busy} onClick={() => decide(false)}>Decline</button>
        </> : <p className="mut">Only your team lead can send or decline this.</p>}
        {source && <button className="btn" aria-expanded={show} onClick={() => setShow(!show)}>{show ? 'Hide' : 'See'} the source</button>}
      </div>
      {warning && <Box title="This may give away a secret" onSubmit={() => decide(true, true)} onClose={() => setWarning(null)}>
        <p>Your reply seems to reveal what {warning.length === 1 ? 'this confidential passage says' : 'these confidential passages say'}:</p>
        {warning.map(line => <blockquote key={line} dir="auto">{line}</blockquote>)}
        <p className="mut">Nothing was sent yet. If you send it anyway, your team’s change history records it.</p>
        <div className="row">
          <button type="button" className="btn" onClick={() => setWarning(null)}>Change my reply</button>
          <button className="btn danger">Send it anyway</button>
        </div>
      </Box>}
      {show && source && <div className="proof"><Paper sheet={fromSource(source)} /></div>}
    </>
  )
}
