import { useState, type FormEvent } from 'react'
import { get, post } from '../api'
import { useAction, useLoad, useRoom } from '../context'
import { fromProof, Paper } from '../Paper'
import type { Comparison, Proof } from '../types'

interface Usual { subject: string; questions: string[]; result: Comparison | null }

export function Compare() {
  const room = useRoom()
  const { data: usual, error } = useLoad(() => get<Usual>('/insights/compare'))
  const { busy, run } = useAction()
  const [made, setMade] = useState<Comparison | null>(null)
  const [hidden, setHidden] = useState<number[]>([])
  const [open, setOpen] = useState<Proof | null>(null)
  const table = made ?? usual?.result

  const build = (subject: string, questions: string[]) => run(async () => {
    room.sweep()
    setMade(await post<Comparison>('/insights/compare', { subject, questions }))
    setHidden([]); setOpen(null)
  })
  const own = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const questions = String(form.get('questions')).split(',').map(q => q.trim()).filter(Boolean)
    if (questions.length > 5) return room.toast('Use at most five questions')
    build(String(form.get('subject')), questions)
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
      {usual && !table && (
        <div className="row start"><button className="btn go" disabled={busy} onClick={() => build(usual.subject, usual.questions)}>{busy ? 'Reading every document' : `Compare every ${usual.subject}`}</button></div>
      )}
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
        <form className="pane new" onSubmit={own}>
          <div><label htmlFor="subject">Compare something else</label><input className="f" id="subject" name="subject" minLength={2} maxLength={60} required placeholder="release" /></div>
          <div><label htmlFor="questions">Questions, separated by commas</label><input className="f" id="questions" name="questions" minLength={2} required placeholder="Date, Status, Owner" /></div>
          <button className="btn go" disabled={busy}>{busy ? 'Reading' : 'Compare'}</button>
        </form>
      </>}
    </>
  )
}
