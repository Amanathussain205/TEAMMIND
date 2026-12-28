import type { ReactNode } from 'react'
import { direction, parse, type Inline } from './markdown'
import type { Source } from './types'

const plain = (parts: Inline[]) => parts.map(part => part.kind === 'cite' ? '' : part.text).join('')

/** An answer with its numbered source buttons. */
export function AnswerText({ text, sources, open, onOpen }: {
  text: string; sources: Source[]; open: Source | null; onOpen: (source: Source) => void
}) {
  const show = (parts: Inline[]): ReactNode => parts.map((part, i) => {
    if (part.kind !== 'cite') return part.kind === 'bold' ? <strong key={i}>{part.text}</strong> : part.text
    const source = sources.find(s => s.number === part.number)
    if (!source) return null
    return (
      <button key={i} className={`cite ${open === source ? 'on' : ''}`} onClick={() => onOpen(source)}
        aria-label={`Source ${part.number}: ${source.document_title}`}>{part.number}</button>
    )
  })
  return (
    <div className="a" dir={direction(text)}>
      {parse(text).map((block, i) => {
        if ('lines' in block) return block.kind === 'h' ? <h3 key={i} dir={direction(plain(block.lines[0]))}>{show(block.lines[0])}</h3> : <p key={i} dir={direction(block.lines.map(plain).join(' '))}>{block.lines.map((line, n) => <span key={n}>{n > 0 && <br />}{show(line)}</span>)}</p>
        if ('rows' in block) return (
          <div className="answer-table" key={i}><table>
            <thead><tr>{block.head.map((cell, n) => <th key={n}>{show(cell)}</th>)}</tr></thead>
            <tbody>{block.rows.map((row, r) => <tr key={r}>{row.map((cell, n) => <td key={n}>{show(cell)}</td>)}</tr>)}</tbody>
          </table></div>
        )
        const List = block.kind
        return <List key={i}>{block.items.map((item, n) => <li key={n} dir={direction(plain(item))}>{show(item)}</li>)}</List>
      })}
    </div>
  )
}
