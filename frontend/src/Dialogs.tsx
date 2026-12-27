import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'

export function Box({ title, onSubmit, onClose, children }: { title: string; onSubmit: () => void; onClose: () => void; children: ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => { dialog.current?.showModal() }, [])
  const submit = (event: FormEvent) => { event.preventDefault(); onSubmit(); onClose() }
  return (
    <dialog ref={dialog} className="box" aria-labelledby="box-title" onClose={onClose}>
      <form onSubmit={submit}>
        <h2 id="box-title">{title}</h2>
        {children}
      </form>
    </dialog>
  )
}

/** Something that cannot be undone. With `type`, the person must also type that word. */
export interface Question { title: string; text: string; action: string; type?: string; onYes: () => void }

/** "Are you sure?" The safe button comes first, so it has the focus and Enter never deletes by accident. */
export function Confirm({ question, onClose }: { question: Question; onClose: () => void }) {
  const [typed, setTyped] = useState('')
  const { title, text, action, type, onYes } = question
  return (
    <Box title={title} onSubmit={onYes} onClose={onClose}>
      <p>{text}</p>
      {type && <div><label htmlFor="box-type">Type {type} to continue</label><input className="f" id="box-type" value={typed} autoComplete="off" onChange={event => setTyped(event.target.value)} /></div>}
      <div className="row">
        <button type="button" className="btn" onClick={onClose}>Keep it</button>
        <button className="btn danger" disabled={!!type && typed.trim().toLowerCase() !== type.toLowerCase()}>{action}</button>
      </div>
    </Box>
  )
}

const today = () => new Date().toLocaleDateString('en-CA') // YYYY-MM-DD in the visitor's own time zone

/** How old a document is, asked when a file is added and when it is corrected later. */
export function DocumentAge({ name, date, old, action, onSave, onClose }: {
  name: string; date?: string; old?: boolean; action: string; onSave: (date: string, old: boolean) => void; onClose: () => void
}) {
  const [day, setDay] = useState(date ?? today())
  const [replaced, setReplaced] = useState(old ?? false)
  return (
    <Box title={name} onSubmit={() => onSave(day, replaced)} onClose={onClose}>
      <div><label htmlFor="box-date">When was this document written?</label>
        <input className="f" id="box-date" type="date" value={day} max={date && date > today() ? date : today()} required onChange={event => setDay(event.target.value)} /></div>
      <label className="tick"><input type="checkbox" checked={replaced} onChange={event => setReplaced(event.target.checked)} />
        <span>This is an old version<small>Normal answers leave it out. Then and now still reads it.</small></span></label>
      <div className="row">
        <button type="button" className="btn" onClick={onClose}>Cancel</button>
        <button className="btn go">{action}</button>
      </div>
    </Box>
  )
}
