import { useState, type FormEvent } from 'react'
import { get, post } from '../api'
import { ANALYSIS_COST, useAction, useLoad, useRoom } from '../context'
import { Loading } from '../Loading'
import { fromProof, Paper } from '../Paper'
import type { Comparison, Proof } from '../types'

interface Usual { subject: string; questions: string[]; result: Comparison | null }

export function Compare() {
  const room = useRoom()
  const [subject, setSubject] = useState('')
  const [questions, setQuestions] = useState('')
  const { data: usual, error } = useLoad(() => get<Usual>('/insights/compare'))
  const { busy, run } = useAction()
  const [made, setMade] = useState<Comparison | null>(null)
  const [hidden, setHidden] = useState<number[]>([])
  const [open, setOpen] = useState<Proof | null>(null)
  const table = made ?? usual?.result

  const build = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const asked = questions.split(',').map(q => q.trim()).filter(Boolean)
    if (!asked.length || asked.length > 5) return room.toast('Write one to five questions, with commas between them')
    run(async () => {
      room.sweep()
      setMade(await post<Comparison>('/insights/compare', { subject, questions: asked }))
      setHidden([]); setOpen(null)
    })
  }
  const toggle = (i: number) => {
    if (!hidden.includes(i) && hidden.length === table!.questions.length - 1) return room.toast('Keep at least one question')
    setHidden(hidden.includes(i) ? hidden.filter(n => n !== i) : [...hidden, i]); setOpen(null)
  }
  const columns = table?.questions.map((name, i) => ({ name, i })).filter(({ i }) => !hidden.includes(i)) ?? []

  return (
    <>
      <h1>Compare things side by side</h1>
      <p className="lead">TeamMind reads every document and fills one cell per question. Select a cell to see the sentence behind it.</p>
      {error && <p className="problem" role="alert">{error}</p>}
      {!usual && !error && <Loading />}
      {usual && <form className="pane new" onSubmit={build}>
        <div><label htmlFor="subject">What to compare</label><input className="f" id="subject" value={subject} onChange={event => setSubject(event.target.value)} minLength={2} maxLength={60} required autoComplete="off" placeholder={usual.subject} /></div>
        <div><label htmlFor="questions">Questions, separated by commas</label><input className="f" id="questions" value={questions} onChange={event => setQuestions(event.target.value)} minLength={2} required autoComplete="off" placeholder={usual.questions.join(', ')} /></div>
        <button className="btn go" disabled={busy}>{busy ? 'Reading every document' : 'Compare'}</button>
        <p className="mut sm wide">{room.personal && `Counts as ${ANALYSIS_COST} of today’s questions. `}<button type="button" className="link" onClick={() => { setSubject(usual.subject); setQuestions(usual.questions.join(', ')) }}>Fill in an example</button></p>
      </form>}
      {table && <>
        <div className="chips" role="group" aria-label="Questions to show">
          {table.questions.map((name, i) => <button key={name} aria-pressed={!hidden.includes(i)} onClick={() => toggle(i)}>{name}</button>)}
        </div>
        {table.rows.length === 0 ? <p className="lead">Your documents do not describe any {table.subject}.</p> : (
          <div className={`two ${open ? '' : 'no'}`}>
            <div className="pane tw"><table>
              <thead><tr><th />{columns.map(({ name }) => <th scope="col" key={name}>{name}</th>)}</tr></thead>
              <tbody>{table.rows.map((row, r) => (
                <tr key={r}><th scope="row">{row.item}</th>{columns.map(({ name, i }) => {
                  const cell = row.cells[i]
                  return <td key={i}>{cell
                    ? <button data-l={name} className={open === cell ? 'on' : ''} onClick={() => setOpen(open === cell ? null : cell)}><span className={/^\d+$/.test(cell.value) ? 'big' : ''}>{cell.value}</span></button>
                    : <em data-l={name}><span>Not stated</span></em>}</td>
                })}</tr>))}</tbody>
            </table></div>
            {open && <Paper sheet={fromProof(open)} onClose={() => setOpen(null)} />}
          </div>
        )}
      </>}
    </>
  )
}
