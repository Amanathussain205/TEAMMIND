import type { ReactNode } from 'react'
import { useRoom } from './context'
import type { ReadRequest } from './Reader'
import { niceDate } from './teams'
import type { Proof, Source } from './types'

interface Sheet { title: string; by?: string; old?: boolean; section?: string; passage: string; quote: string; open: ReadRequest }

export const fromProof = (p: Proof): Sheet =>
  ({ title: p.document_title, by: `${p.writer}, ${niceDate(p.date)}`, old: p.superseded, section: p.section, passage: '', quote: p.quote,
    open: { title: p.document_title, quote: p.quote } })

export const fromSource = (s: Source): Sheet =>
  ({ title: s.document_title, section: s.passage_section, passage: s.passage, quote: s.quote,
    open: { source: s.source, quote: s.quote } })

/** The sentence, marked inside the paragraph it comes from. Everything is text copied from the document. */
function Marked({ passage, quote }: { passage: string; quote: string }) {
  const at = passage.indexOf(quote)
  if (!quote) return <p>This document was read as a whole.</p>
  if (at < 0) return <mark>{quote}</mark>
  return <p className="passage">{passage.slice(0, at)}<mark>{quote}</mark>{passage.slice(at + quote.length)}</p>
}

/** One document sheet with the passage behind an answer. */
export function Paper({ sheet, onClose, children }: { sheet: Sheet; onClose?: () => void; children?: ReactNode }) {
  const { read } = useRoom()
  return (
    <article className="paper" key={sheet.title + sheet.quote}>
      {onClose && <button className="x" onClick={onClose} aria-label="Close document">×</button>}
      {sheet.old && <span className="old">Old version</span>}
      <h3>{sheet.title}</h3>
      <p className="by">{sheet.by ?? 'From your documents'}</p>
      <div className="ln" style={{ width: '94%' }} /><div className="ln" style={{ width: '78%' }} />
      {sheet.section && <h4>{sheet.section}</h4>}
      <Marked passage={sheet.passage} quote={sheet.quote} />
      <div className="ln" style={{ width: '97%', marginTop: 18 }} /><div className="ln" style={{ width: '52%' }} />
      <button className="whole" onClick={() => read(sheet.open)}>Open the whole document</button>
      {children}
    </article>
  )
}
