import { useRef, useState } from 'react'
import { change, get, post, remove } from '../api'
import { ANALYSIS_COST, useAction, useLoad, useRoom } from '../context'
import { DocumentAge } from '../Dialogs'
import { Loading } from '../Loading'
import { fromProof, Paper } from '../Paper'
import { niceDate, TEAMS } from '../teams'
import type { Conflict, DocumentItem } from '../types'

interface Check { conflicts: Conflict[]; documents: number }

export function Documents() {
  const room = useRoom()
  const { data: documents, error, reload } = useLoad(() => get<DocumentItem[]>('/documents'))
  const { data: check, set: setCheck } = useLoad(() => get<{ result: Check | null }>('/insights/conflicts'))
  const { busy, run } = useAction()
  const file = useRef<HTMLInputElement>(null)
  const [adding, setAdding] = useState<File | null>(null) // chosen, and waiting for its date
  const [leftOut, setLeftOut] = useState('')
  const [dating, setDating] = useState<DocumentItem | null>(null)
  const result = check?.result
  const undecided = result?.conflicts.filter(c => !c.decided) ?? []
  const disputed = new Set(undecided.flatMap(c => [c.first.document_title, c.second.document_title]))

  const upload = (chosen: File, date?: string, old = false) => run(async () => {
    const form = new FormData()
    form.append('file', chosen)
    if (date) form.append('document_date', date)
    form.append('old', String(old))
    const added = await post<{ document_title: string; replaced: boolean; left_out: number }>('/documents/upload', form)
    if (added.left_out) setLeftOut(`${added.document_title} gave orders to an AI in ${added.left_out === 1 ? 'one place' : `${added.left_out} places`}. TeamMind left out that text up to the end of its paragraph, so nobody can steer your answers that way. Open the document to see where, and check that nothing you need is missing.`)
    room.toast(`${added.document_title} ${added.replaced ? 'was updated' : 'was added'}. ${old ? 'Then and now can read it' : 'You can ask about it now'}`)
    await reload()
    setCheck(await get<{ result: Check | null }>('/insights/conflicts'))
    room.refreshCounts()
  })
  const setAge = (document: DocumentItem, date: string, old: boolean) => run(async () => {
    await change('/documents', { source: document.source, date, old })
    await reload()
    setCheck(await get<{ result: Check | null }>('/insights/conflicts'))
    room.refreshCounts()
  })
  const forget = (document: DocumentItem) => run(async () => {
    await remove(`/documents?source=${encodeURIComponent(document.source)}`)
    room.toast(`${document.title} was deleted. Answers in your chats that used it stay until you delete the chat`)
    await reload()
    setCheck(await get<{ result: Check | null }>('/insights/conflicts'))
    room.refreshCounts()
  })
  const decide = (key: string, decision: 'first' | 'second' | 'both') => run(async () =>
    {
    setCheck({ result: await post<Check>('/insights/conflicts/decide', { key, decision }) }); room.refreshCounts() })

  const add = <>
    <button className={`btn ${documents?.length ? '' : 'go'}`} disabled={busy} onClick={() => file.current?.click()}>{busy ? 'One moment' : 'Add a Word, PDF or Markdown file'}</button>
    <input ref={file} type="file" accept=".docx,.pdf,.md" hidden onChange={event => { const chosen = event.target.files?.[0]; event.target.value = ''; if (chosen) room.personal ? setAdding(chosen) : upload(chosen) }} />
    {adding && <DocumentAge name={adding.name} action="Add document" onSave={(date, old) => upload(adding, date, old)} onClose={() => setAdding(null)} />}
  </>
  if (documents?.length === 0) return (
    <>
      <h1>Add your first document</h1>
      <p className="lead">This room is empty. TeamMind answers only from the Word, PDF and Markdown files you add here.</p>
      <div className="row start">{add}</div>
      {room.personal && <Privacy />}
    </>
  )
  return (
    <>
      <h1>{!result ? 'Do your documents agree with each other?' : undecided.length ? 'These documents disagree' : result.conflicts.length ? 'Every conflict has a decision' : 'Your documents agree with each other'}</h1>
      <p className="lead">{result ? 'You decide which one is right. TeamMind records it and never changes a document.' : 'TeamMind compares prices, dates and rules across every document, including the old versions.'}</p>
      {error && <p className="problem" role="alert">{error}</p>}
      <div className="row start">
        {check && !result && <button className="btn go" disabled={busy} onClick={() => run(async () => { room.sweep(); setCheck({ result: await post<Check>('/insights/conflicts') }); room.refreshCounts() })}>{busy ? 'Reading every document' : 'Check for conflicts'}</button>}
        {room.personal && check && !result && <span className="mut sm">Counts as {ANALYSIS_COST} of today’s questions</span>}
        {add}
      </div>
      {leftOut && <p className="problem" role="alert">{leftOut}</p>}
      {room.personal && <Privacy />}
      {!documents && !error && <Loading />}
      {result?.conflicts.map(c => (
        <section className="pane clash" key={c.key}>
          <h2>{c.topic}: {c.first.value} or {c.second.value}?</h2>
          <div className="vs"><Paper sheet={fromProof(c.first)} /><Paper sheet={fromProof(c.second)} /></div>
          {c.decided
            ? <p className="done">{c.decided.by} decided: {c.decided.decision === 'both' ? 'both are right' : `${c.decided.decision === 'first' ? c.first.value : c.second.value} is right`}</p>
            : <div className="row">
              <button className="btn go" disabled={busy} onClick={() => decide(c.key, 'second')}>The newer one is right</button>
              <button className="btn" disabled={busy} onClick={() => decide(c.key, 'first')}>The older one is right</button>
              <button className="btn" disabled={busy} onClick={() => decide(c.key, 'both')}>Both are right</button>
            </div>}
        </section>
      ))}
      <ul className="pane docs">{documents?.map(d => (
        <li key={d.source}>
          <div><button className="title" onClick={() => room.read({ source: d.source })}>{d.title}</button><p>{d.writer}, {niceDate(d.date)}</p></div>
          <span className={`st ${disputed.has(d.title) ? 'w' : d.superseded ? 'o' : ''}`}>{disputed.has(d.title) ? 'Needs a decision' : d.superseded ? 'Old version' : d.shared ? 'Shared' : d.uploaded ? 'Added by your team' : 'Current'}</span>
          {d.mine && <>
            <button className="link" disabled={busy} aria-label={`Change the date of ${d.title}`} onClick={() => setDating(d)}>Date</button>
            <button className="link" disabled={busy} aria-label={`Delete ${d.title}`} onClick={() => room.confirm({
              title: `Delete ${d.title}?`, text: 'It is deleted for good. To use it again, you must add the file again.', action: 'Delete document', onYes: () => forget(d),
            })}>Delete</button>
          </>}
        </li>))}</ul>
      {dating && <DocumentAge name={dating.title} date={dating.date} old={dating.superseded} action="Save" onSave={(date, old) => setAge(dating, date, old)} onClose={() => setDating(null)} />}
    </>
  )
}

function Privacy() {
  const { user } = useRoom()
  return <p className="mut sm note">Everyone in the {TEAMS[user.team_id].name} team of {user.organization} sees these documents. Only the person who added one, or the team lead, can change or delete it. The other teams never see them. Their text is sent to OpenAI to answer you. Up to 20 files for your team, 4 MB each.</p>
}
