import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { get } from './api'
import type { View } from './context'
import { Icon, type IconName } from './icons'
import { matches } from './markdown'
import type { ReadRequest } from './Reader'
import type { ChatSummary, DocumentItem } from './types'

interface Hit { key: string; icon: IconName; name: string; kind: string; run: () => void }

/** Ctrl+K: jump to a page, a document or an earlier chat, or ask right away. */
export function Finder({ pages, chats, onPage, onChat, onRead, onAsk, onClose }: {
  pages: [View, string][]; chats: ChatSummary[]; onPage: (view: View) => void; onChat: (id: number) => void
  onRead: (request: ReadRequest) => void; onAsk: (question: string) => void; onClose: () => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const list = useRef<HTMLUListElement>(null)
  const [text, setText] = useState('')
  const [at, setAt] = useState(0)
  const [documents, setDocuments] = useState<DocumentItem[]>([])
  useEffect(() => { dialog.current?.showModal(); get<DocumentItem[]>('/documents').then(setDocuments, () => {}) }, [])

  const hits = useMemo(() => {
    const all: Hit[] = [
      ...pages.map(([view, name]): Hit => ({ key: view, icon: 'page', name, kind: 'Page', run: () => onPage(view) })),
      ...chats.map((c): Hit => ({ key: `c${c.id}`, icon: 'chat', name: c.title, kind: 'Chat', run: () => onChat(c.id) })),
      ...documents.map((d): Hit => ({ key: d.source, icon: 'doc', name: d.title, kind: d.superseded ? 'Old version' : 'Document', run: () => onRead({ source: d.source }) })),
    ]
    const found = all.filter(hit => matches(hit.name, text))
    const question = text.trim()
    return question.length < 3 ? found : [...found, { key: 'ask', icon: 'ask', name: question, kind: 'Ask this', run: () => onAsk(question) } as Hit]
  }, [text, documents, chats, pages, onPage, onChat, onRead, onAsk])
  const chosen = Math.min(at, hits.length - 1)
  useEffect(() => { list.current?.children[chosen]?.scrollIntoView({ block: 'nearest' }) }, [chosen])

  const open = (hit?: Hit) => { if (hit) { dialog.current?.close(); hit.run() } }
  const keys = (event: KeyboardEvent) => {
    if (event.key === 'ArrowDown') setAt((chosen + 1) % hits.length)
    else if (event.key === 'ArrowUp') setAt((chosen - 1 + hits.length) % hits.length)
    else if (event.key === 'Enter' && !event.nativeEvent.isComposing) open(hits[chosen])
    else return
    event.preventDefault()
  }
  return (
    <dialog className="finder" ref={dialog} onClose={onClose} aria-label="Search"
      onClick={event => { if (event.target === dialog.current) dialog.current.close() }}>
      <div className="find-in"><Icon name="search" size={20} />
        <input name="find" autoFocus autoComplete="off" role="combobox" aria-expanded="true" aria-controls="hits" aria-activedescendant={hits.length ? `hit-${chosen}` : undefined}
          aria-label="Find a page, document or chat" placeholder="Find a page, document or chat, or ask" value={text}
          onChange={event => { setText(event.target.value); setAt(0) }} onKeyDown={keys} />
      </div>
      <ul id="hits" role="listbox" ref={list} aria-label="Results">{hits.map((hit, i) => (
        <li key={hit.key} id={`hit-${i}`} role="option" aria-selected={i === chosen} onPointerMove={() => setAt(i)} onClick={() => open(hit)}>
          <Icon name={hit.icon} /><span dir="auto">{hit.name}</span><small>{hit.kind}</small>
        </li>))}</ul>
      {hits.length === 0 && <p className="mut">Nothing with these words</p>}
    </dialog>
  )
}
