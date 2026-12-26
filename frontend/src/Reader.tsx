import { useEffect, useRef, useState } from 'react'
import { get } from './api'
import { messageOf } from './context'
import { splitAt } from './markdown'
import { niceDate } from './teams'
import type { DocumentItem, DocumentText } from './types'

/** What to open: by file, or by title when only the title is known. */
export interface ReadRequest { source?: string; title?: string; quote?: string }

/** A whole document over the page, scrolled to the sentence behind an answer. */
export function Reader({ request, onClose }: { request: ReadRequest; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const mark = useRef<HTMLElement>(null)
  const [text, setText] = useState<DocumentText | null>(null)
  const [problem, setProblem] = useState('')

  useEffect(() => { dialog.current?.showModal() }, [])
  useEffect(() => {
    let gone = false
    const load = async () => {
      const source = request.source
        ?? (await get<DocumentItem[]>('/documents')).find(d => d.title === request.title)?.source ?? ''
      return get<DocumentText>(`/documents/text?source=${encodeURIComponent(source)}`)
    }
    load().then(found => { if (!gone) setText(found) }, error => { if (!gone) setProblem(messageOf(error)) })
    return () => { gone = true }
  }, [request])
  useEffect(() => { mark.current?.scrollIntoView({ block: 'center' }) }, [text])

  let marked = false // only the first place that matches
  const line = (content: string) => {
    const parts = !marked && request.quote ? splitAt(content, request.quote) : null
    if (!parts) return content
    marked = true
    return <>{parts[0]}<mark ref={mark}>{parts[1]}</mark>{parts[2]}</>
  }
  return (
    <dialog className="reader" ref={dialog} onClose={onClose} aria-label={text?.title ?? 'Document'}
      onClick={event => { if (event.target === dialog.current) dialog.current.close() }}>
      <article className="paper full">
        <button className="x" onClick={() => dialog.current?.close()} aria-label="Close document">×</button>
        {problem && <p>{problem}</p>}
        {!text && !problem && <p role="status">Opening the document</p>}
        {text && <>
          {text.superseded && <span className="old">Old version</span>}
          <h3>{text.title}</h3>
          <p className="by">{text.writer}, {niceDate(text.date)}</p>
          {text.sections.map((section, i) => (
            <section key={i}><h4>{section.heading}</h4>{section.text.split('\n').map((l, n) => <p key={n}>{line(l)}</p>)}</section>
          ))}
        </>}
      </article>
    </dialog>
  )
}
