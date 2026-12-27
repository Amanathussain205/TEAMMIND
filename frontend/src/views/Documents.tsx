import { useRef } from 'react'
import { get, post, remove } from '../api'
import { useAction, useLoad, useRoom } from '../context'
import { fromProof, Paper } from '../Paper'
import { niceDate } from '../teams'
import type { Conflict, DocumentItem } from '../types'

interface Check { conflicts: Conflict[]; documents: number }

export function Documents() {
  const room = useRoom()
  const { data: documents, error, reload } = useLoad(() => get<DocumentItem[]>('/documents'))
  const { data: check, set: setCheck } = useLoad(() => get<{ result: Check | null }>('/insights/conflicts'))
  const { busy, run } = useAction()
  const file = useRef<HTMLInputElement>(null)
  const result = check?.result
  const undecided = result?.conflicts.filter(c => !c.decided) ?? []
  const disputed = new Set(undecided.flatMap(c => [c.first.document_title, c.second.document_title]))

  const upload = (chosen: File) => run(async () => {
    const form = new FormData()
    form.append('file', chosen)
    const added = await post<{ document_title: string; replaced: boolean }>('/documents/upload', form)
    room.toast(`${added.document_title} ${added.replaced ? 'was updated' : 'was added'}. You can ask about it now`)
    await reload()
    setCheck(await get<{ result: Check | null }>('/insights/conflicts'))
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

  const adding = <>
    <button className={`btn ${documents?.length ? '' : 'go'}`} disabled={busy} onClick={() => file.current?.click()}>{busy ? 'One moment' : 'Add a Word or PDF file'}</button>
    <input ref={file} type="file" accept=".docx,.pdf" hidden onChange={event => { const chosen = event.target.files?.[0]; event.target.value = ''; if (chosen) upload(chosen) }} />
  </>
  if (documents?.length === 0) return (
    <>
      <h1>Add your first document</h1>
      <p className="lead">This room is empty. TeamMind answers only from the Word and PDF files you add here.</p>
      <div className="row start">{adding}</div>
      {room.personal && <Privacy />}
    </>
  )
  return (
    <>
      <h1>{!result ? 'Do your documents agree with each other?' : undecided.length ? 'These documents disagree' : result.conflicts.length ? 'Every conflict has a decision' : 'Your documents agree with each other'}</h1>
      <p className="lead">{result ? 'You decide which one is right. TeamMind records it and never changes a document.' : 'TeamMind compares prices, dates and rules across every document, including the old versions.'}</p>
      {error && <p className="problem" role="alert">{error}</p>}
      <div className="row start">
        {check && !result && <button className="btn go" disabled={busy} onClick={() => run(async () => { room.sweep(); setCheck({ result: await post<Check>('/insights/conflicts') }) })}>{busy ? 'Reading every document' : 'Check for conflicts'}</button>}
        {adding}
      </div>
      {room.personal && <Privacy />}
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
          <span className={`st ${disputed.has(d.title) ? 'w' : d.superseded ? 'o' : ''}`}>{disputed.has(d.title) ? 'Needs a decision' : d.superseded ? 'Old version' : d.shared ? 'Shared' : d.uploaded ? (room.personal ? 'Added by you' : 'Added by your team') : 'Current'}</span>
          {room.personal && <button className="link" disabled={busy} aria-label={`Delete ${d.title}`} onClick={() => forget(d)}>Delete</button>}
        </li>))}</ul>
    </>
  )
}

const Privacy = () => <p className="mut sm">Only you can see these documents. Their text is stored in your private space and sent to OpenAI to answer you. Up to 20 files, 4 MB each.</p>
