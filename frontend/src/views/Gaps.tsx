import { useState } from 'react'
import { get, post } from '../api'
import { useAction, useLoad, useRoom } from '../context'
import { Loading } from '../Loading'
import { direction } from '../markdown'
import type { Gap } from '../types'

export function Gaps() {
  const { data: gaps, set, error } = useLoad(() => get<Gap[]>('/gaps'))
  const { data: team } = useLoad(() => get<{ teammates: string[] }>('/profile'))
  const change = (next: Gap) => set(gaps!.map(gap => gap.id === next.id ? next : gap))
  return (
    <>
      <h1>What your documents can’t answer yet</h1>
      <p className="lead">Every question TeamMind couldn’t answer lands here, so the team knows what to write down next.</p>
      {error && <p className="problem" role="alert">{error}</p>}
      {!gaps && !error && <Loading />}
      {gaps?.length === 0 && <p className="lead">Nothing here yet. Unanswered questions appear on their own.</p>}
      <div className="list">{gaps?.map(gap => <GapCard key={gap.id} gap={gap} teammates={team?.teammates ?? []} onChange={change} />)}</div>
    </>
  )
}

function GapCard({ gap, teammates, onChange }: { gap: Gap; teammates: string[]; onChange: (gap: Gap) => void }) {
  const { user, personal, ask, toast, refreshCounts } = useRoom()
  const [writing, setWriting] = useState(false)
  const { busy, run } = useAction()
  const [person, setPerson] = useState('')
  const chosen = person || teammates.find(name => name !== user.name) || user.name
  const send = (status: Gap['status']) => run(async () => {
    onChange(await post<Gap>(`/gaps/${gap.id}`, { status, assignee: status === 'assigned' ? chosen : null }))
    refreshCounts()
  })
  const answer = (text: string) => run(async () => {
    onChange(await post<Gap>(`/gaps/${gap.id}/answer`, { text }))
    setWriting(false); refreshCounts()
    toast('Saved as a document of your team. You can ask it now')
  })
  return (
    <section className="pane item">
      <h2 dir={direction(gap.question)}>{gap.question}</h2>
      <p className="mut">Asked {gap.times === 1 ? 'once' : `${gap.times} times`}</p>
      {writing ? (
        <form className="after" onSubmit={event => { event.preventDefault(); answer(String(new FormData(event.currentTarget).get('text')).trim()) }}>
          <label htmlFor={`gap-${gap.id}`}>What should TeamMind know? It becomes a document of your team, with your name.</label>
          <textarea id={`gap-${gap.id}`} name="text" dir="auto" required minLength={10} maxLength={4000} autoFocus />
          <div className="row"><button className="btn go" disabled={busy}>{busy ? 'Saving' : 'Save the answer'}</button><button type="button" className="btn" onClick={() => setWriting(false)}>Cancel</button></div>
        </form>
      ) : gap.status === 'open' ? (
        <div className="row">
          {!personal && <select name="person" aria-label="Who should write it down" value={chosen} onChange={event => setPerson(event.target.value)}>
            {teammates.map(name => <option key={name}>{name}</option>)}
          </select>}
          <button className="btn go" disabled={busy} onClick={() => setWriting(true)}>Write the answer</button>
          {!personal && <button className="btn" disabled={busy || !teammates.length} onClick={() => send('assigned')}>Give it to them</button>}
          <button className="btn" disabled={busy} onClick={() => send('dismissed')}>Not needed</button>
        </div>
      ) : (
        <div className="row">
          <p className="done">{gap.status === 'assigned' ? `${gap.assignee} will write it down` : gap.status === 'answered' ? 'Your documents answer this now' : 'Marked as not needed'}</p>
          {gap.status === 'answered' && <button className="btn" onClick={() => ask(gap.question)}>Ask it now</button>}
          {gap.status === 'assigned' && <button className="btn" disabled={busy} onClick={() => setWriting(true)}>Write the answer</button>}
          {gap.status !== 'answered' && <button className="link" disabled={busy} onClick={() => send('open')}>Open again</button>}
        </div>
      )}
    </section>
  )
}
