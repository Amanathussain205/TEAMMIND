import { useRef, useState } from 'react'
import { get, post } from '../api'
import { useAction, useLoad, useRoom } from '../context'
import { FullPaper, fromProof, Paper } from '../Paper'
import { niceDate } from '../teams'
import type { Conflict, DocumentItem, DocumentText } from '../types'

interface Check { conflicts: Conflict[]; documents: number }

export function Documents() {
  const room = useRoom()
  const { data: documents, error, reload } = useLoad(() => get<DocumentItem[]>('/documents'))
  const { data: check, set: setCheck } = useLoad(() => get<{ result: Check | null }>('/insights/conflicts'))
  const { busy, run } = useAction()
  const [open, setOpen] = useState<DocumentText | null>(null)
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
  const decide = (key: string, decision: 'first' | 'second' | 'both') => run(async () =>
    setCheck({ result: await post<Check>('/insights/conflicts/decide', { key, decision }) }))

  if (open) return <div className="reading"><button className="link" onClick={() => setOpen(null)}>All documents</button><FullPaper text={open} onClose={() => setOpen(null)} /></div>
  return (
    <>
      <h1>{!result ? 'Do your documents agree with each other?' : undecided.length ? 'These documents disagree' : result.conflicts.length ? 'Every conflict has a decision' : 'Your documents agree with each other'}</h1>
      <p className="lead">{result ? 'You decide which one is right. TeamMind records it and never changes a document.' : 'TeamMind compares prices, dates and rules across every document, including the old versions.'}</p>
      {error && <p className="problem" role="alert">{error}</p>}
      <div className="row start">
        {check && !result && <button className="btn go" disabled={busy} onClick={() => run(async () => { room.sweep(); setCheck({ result: await post<Check>('/insights/conflicts') }) })}>{busy ? 'Reading every document' : 'Check for conflicts'}</button>}
        {!room.demo && <>
          <button className="btn" disabled={busy} onClick={() => file.current?.click()}>Add a Word or PDF file</button>
          <input ref={file} type="file" accept=".docx,.pdf" hidden onChange={event => { const chosen = event.target.files?.[0]; event.target.value = ''; if (chosen) upload(chosen) }} />
        </>}
      </div>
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
          <div><button className="title" onClick={() => run(async () => setOpen(await get<DocumentText>(`/documents/text?source=${encodeURIComponent(d.source)}`)))}>{d.title}</button><p>{d.writer}, {niceDate(d.date)}</p></div>
          <span className={`st ${disputed.has(d.title) ? 'w' : d.superseded ? 'o' : ''}`}>{disputed.has(d.title) ? 'Needs a decision' : d.superseded ? 'Old version' : d.shared ? 'Shared' : d.uploaded ? 'Added by your team' : 'Current'}</span>
        </li>))}</ul>
    </>
  )
}
