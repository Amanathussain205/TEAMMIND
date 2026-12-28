import { useEffect, useRef, useState, type Dispatch, type SetStateAction } from 'react'
import { AnswerText } from '../AnswerText'
import { ApiError, askQuestion, downloadWord, get, post } from '../api'
import { messageOf, useAction, useLoad, useRoom } from '../context'
import { Icon } from '../icons'
import { direction, plainText } from '../markdown'
import { fromSource, Paper } from '../Paper'
import { niceDate, others, TEAMS } from '../teams'
import type { Answer, DocumentItem, Message, Source } from '../types'
import { useRecorder } from '../useRecorder'

export interface Chat { id: number | null; messages: Message[] }
export const emptyChat: Chat = { id: null, messages: [] }

const ABOUT_CHANGE = /\b(still|changed?|changes|previous(ly)?|before|old|used to|earlier|anymore|now)\b/i
let nextKey = 1

export function Ask({ chat, setChat, asked, onAsked }: {
  chat: Chat; setChat: Dispatch<SetStateAction<Chat>>; asked: string; onAsked: () => void
}) {
  const room = useRoom()
  const { toast } = room
  const [text, setText] = useState('')
  const [source, setSource] = useState<Source | null>(null)
  const [hearing, setHearing] = useState(false)
  const thread = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLTextAreaElement>(null)
  const running = useRef<AbortController | null>(null)
  const follow = useRef(true) // keep the newest text in sight, unless the reader scrolled up
  const last = chat.messages.at(-1)
  const busy = !!last && !last.result && !last.error

  useEffect(() => {
    const element = thread.current
    if (element && follow.current && chat.messages.length) element.scrollTop = element.scrollHeight
  }, [chat])
  // Leaving the page stops an unfinished answer, so it must not look like it is still being written.
  useEffect(() => () => {
    running.current?.abort()
    running.current = null
    setChat(now => ({ ...now, messages: now.messages.filter(m => m.result || m.error) }))
  }, [setChat])

  const ask = async (question: string) => {
    question = question.trim()
    if (!question || running.current) return
    const key = nextKey++
    const update = (change: Partial<Message> | ((m: Message) => Partial<Message>)) => setChat(now => ({
      ...now, messages: now.messages.map(m => m.key === key ? { ...m, ...(typeof change === 'function' ? change(m) : change) } : m),
    }))
    const control = running.current = new AbortController()
    follow.current = true
    setText(''); setSource(null)
    setChat(now => ({ ...now, messages: [...now.messages, { key, question, text: '' }] }))
    try {
      let finished = false
      for await (const event of askQuestion(question, chat.id, control.signal)) {
        if (event.type === 'step') { update({ step: event.step, reading: event.documents }); if (event.step === 'search') room.sweep() }
        else if (event.type === 'text') update(m => ({ text: m.text + event.text }))
        else if (event.type === 'error') { update({ error: event.message }); finished = true }
        else {
          finished = true
          setChat(now => ({ ...now, id: event.chat_id }))
          update({ id: event.message_id, result: event.result, text: event.result.answer })
          room.refreshChats()
          if (event.result.answered) post<string[]>(`/messages/${event.message_id}/next`)
            .then(next => update(m => ({ result: { ...m.result!, next_questions: next } })), () => {})
          if (!event.result.answered) { room.hitWalls(); room.refreshCounts() }
          else if (innerWidth > 1080) setSource(event.result.sources.find(s => s.cited) ?? null)
        }
      }
      if (!finished) update({ error: 'The answer was cut off. Please ask again.' })
    } catch (error) {
      if (!control.signal.aborted) update({ error: messageOf(error), limited: error instanceof ApiError && error.status === 429 })
    } finally {
      if (running.current === control) running.current = null
    }
  }
  useEffect(() => { if (asked) { onAsked(); ask(asked) } }, [asked]) // a question sent from another page
  const stopAnswer = () => {
    running.current?.abort()
    running.current = null
    setChat(now => ({ ...now, messages: now.messages.map(m => m.result || m.error ? m : { ...m, error: 'Stopped.' }) }))
  }

  const recorder = useRecorder(async audio => {
    setHearing(true)
    try {
      const form = new FormData()
      form.append('file', audio, 'question')
      setText((await post<{ text: string }>('/voice/transcribe', form)).text)
      toast('Check the words, then send')
      input.current?.focus()
    } catch (error) { toast(messageOf(error)) } finally { setHearing(false) }
  }, toast)

  return (
    <>
      <div id="talk" className={source ? 'src' : ''}>
        <div id="thread" ref={thread} onScroll={event => {
          const box = event.currentTarget
          follow.current = box.scrollHeight - box.scrollTop - box.clientHeight < 60
        }}>
          <PastChats current={chat.id} started={chat.messages.length > 0} />
          {chat.messages.length === 0 && <Start onAsk={ask} />}
          {chat.messages.map(message => (
            <Exchange key={message.key} message={message} source={source} newest={message === last} onAsk={ask}
              onSource={next => setSource(source === next ? null : next)}
              onRate={rating => setChat(now => ({ ...now, messages: now.messages.map(m => m.key === message.key ? { ...m, rating } : m) }))} />
          ))}
        </div>
        {source && <div id="src"><Paper sheet={fromSource(source)} onClose={() => setSource(null)} /></div>}
      </div>
      <form className={`bar ${recorder.recording ? 'live' : ''}`} onSubmit={event => { event.preventDefault(); ask(text) }}>
        <textarea ref={input} name="question" rows={1} value={text} maxLength={2000} dir="auto" aria-label="Your question"
          placeholder={recorder.recording ? 'Listening. Speak in Urdu or English' : hearing ? 'Writing down what you said' : chat.messages.length ? 'Ask a follow-up' : 'Ask your team’s documents'}
          onChange={event => setText(event.target.value)}
          onKeyDown={event => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); ask(text) } }} />
        <button type="button" className="btn mic" disabled={hearing || busy} aria-pressed={recorder.recording}
          aria-label={recorder.recording ? 'Stop recording' : 'Ask with your voice'} onClick={recorder.recording ? recorder.stop : recorder.start}>
          {recorder.recording ? 'Done' : <Icon name="mic" size={20} />}
        </button>
        {busy ? <button type="button" className="btn" onClick={stopAnswer}>Stop</button> : <button className="btn go" disabled={!text.trim()}>Ask</button>}
      </form>
    </>
  )
}

/** Loads a saved chat. */
export async function loadChat(id: number): Promise<Chat> {
  const saved = await get<{ id: number; messages: { id: number; question: string; result: Answer; rating: Message['rating'] }[] }>(`/chats/${id}`)
  return { id, messages: saved.messages.map(m => ({ ...m, key: nextKey++, text: m.result.answer })) }
}

/** Earlier chats, newest first. Only their owner ever sees them. */
export function ChatList({ current, started, onOpen }: { current: number | null; started: boolean; onOpen?: () => void }) {
  const { chats, openChat, newChat, forgetChat } = useRoom()
  return (
    <>
      <div className="chats-head"><h2>Your chats</h2>{started && <button onClick={() => { newChat(); onOpen?.() }}>New chat</button>}</div>
      <ul>{chats.map(chat => (
        <li key={chat.id}>
          <button dir={direction(chat.title)} aria-current={chat.id === current || undefined} onClick={() => { openChat(chat.id); onOpen?.() }}>{chat.title}</button>
          <button className="x" aria-label={`Delete chat: ${chat.title}`} onClick={() => forgetChat(chat.id)}>×</button>
        </li>))}</ul>
      {!chats.length && <p className="mut sm">They are saved here. Only you can see them.</p>}
    </>
  )
}

/** On a phone there is no room beside the page, so the chats open above it. */
function PastChats({ current, started }: { current: number | null; started: boolean }) {
  const [open, setOpen] = useState(false)
  return (
    <div className="past">
      <button className="link" aria-expanded={open} onClick={() => setOpen(!open)}>Your chats</button>
      {open && <div className="pane"><ChatList current={current} started={started} onOpen={() => setOpen(false)} /></div>}
    </div>
  )
}

/** The start page: ideas to ask, and what waits for this team. */
function Start({ onAsk }: { onAsk: (question: string) => void }) {
  const { user, personal, counts, go, read } = useRoom()
  const { data: documents } = useLoad(() => get<DocumentItem[]>('/documents'))
  const newest = documents?.filter(d => !d.superseded).slice(0, 5) ?? []
  const waiting = ([
    [counts.requests, 'requests', counts.requests === 1 ? 'question from another team' : 'questions from other teams', 'Reply'],
    [counts.conflicts, 'docs', counts.conflicts === 1 ? 'place where your documents disagree' : 'places where your documents disagree', 'Decide'],
    [counts.gaps, 'gaps', counts.gaps === 1 ? 'question nobody has answered yet' : 'questions nobody has answered yet', 'Fill in'],
  ] as const).filter(([count]) => count > 0)
  return (
    <div className="home">
      <h1>What do you need, {user.name.split(' ')[0]}?</h1>
      <p className="lead">{documents?.length === 0 ? `Your ${TEAMS[user.team_id].name} room is empty. Add a document, then ask about it.` : personal ? `Answers come only from the documents your ${TEAMS[user.team_id].name} team added.` : `Answers come only from ${TEAMS[user.team_id].name} documents and the shared company overview.`}</p>
      {documents?.length === 0 && <div className="row start"><button className="btn go" onClick={() => go('docs')}>Add your first document</button></div>}
      <div className="sug">{newest.slice(0, 3).map(d => d.title.startsWith('Note: ') ? `${d.title.slice(6)}?` : `What are the main points of ${d.title}?`).map(q => <button key={q} onClick={() => onAsk(q)}>{q}<Icon name="ask" /></button>)}</div>
      <div className={waiting.length ? 'below' : 'below alone'}>
      {waiting.length > 0 && <section className="waits">
        <h2>Waiting for your team</h2>
        <ul>{waiting.map(([count, view, what, action]) => (
          <li key={view}><button onClick={() => go(view)}><b>{count}</b><span>{what}</span><em>{action}</em></button></li>))}</ul>
      </section>}
      {newest.length > 0 && <section>
        <h2>Newest in your room</h2>
        <ul className="sheets">{newest.map(d => (
          <li key={d.source}><button onClick={() => read({ source: d.source })}><b>{d.title}</b><span>{d.writer}<br />{niceDate(d.date)}</span></button></li>))}</ul>
      </section>}
      </div>
    </div>
  )
}

const STEPS = { understand: 'Reading your question', search: 'Searching your documents', read: 'Reading the best documents' }

function Exchange({ message, source, newest, onAsk, onSource, onRate }: {
  message: Message; source: Source | null; newest: boolean; onAsk: (question: string) => void; onSource: (source: Source) => void; onRate: (rating: 'up' | 'down' | null) => void
}) {
  const room = useRoom()
  const { run } = useAction()
  const [showSearch, setShowSearch] = useState(false)
  const [asking, setAsking] = useState(false) // the small "what was wrong?" form
  const { result } = message
  const copy = () => navigator.clipboard.writeText(plainText(result!.answer))
    .then(() => room.toast('Copied'), () => room.toast('Your browser did not allow copying'))
  const rate = (rating: 'up' | 'down', note = '') => run(async () => {
    const next = message.rating === rating && !note ? null : rating
    await post(`/messages/${message.id}/feedback`, { rating: next, note })
    onRate(next)
    setAsking(next === 'down' && !note)
    if (note) room.toast('Thank you. Your note is saved')
  })
  return (
    <section className="qa">
      <p className="u" dir={direction(message.question)}>{message.question}</p>
      {message.text && <AnswerText text={message.text} sources={result?.sources ?? []} open={source} onOpen={onSource} />}
      {message.error && <p className="problem" role="alert">{message.error}</p>}
      {message.error && !message.limited && newest && <button className="btn after" onClick={() => onAsk(message.question)}>Ask again</button>}
      {!result && !message.error && <div className="waiting" role="status">{!message.text && (message.reading?.length ? `Reading ${message.reading.join(', ')}` : STEPS[message.step ?? 'understand'])}<div className="think" /></div>}
      {result && (
        <>
          {!result.answered && <div className="row">
            <button className="btn" onClick={() => room.go('gaps')}>See it in Gaps</button>
            <button className="btn" onClick={() => room.askTeam(result.trace?.query ?? message.question)}>Ask another team</button>
          </div>}
          <div className="acts">
            {result.answered && <button onClick={copy}><Icon name="copy" />Copy</button>}
            {result.answered && <button onClick={() => run(() => downloadWord(message.id!))}><Icon name="word" />Word file</button>}
            <button aria-expanded={showSearch} onClick={() => setShowSearch(!showSearch)}><Icon name="trace" />How it searched</button>
            {result.answered && ABOUT_CHANGE.test(message.question) && <button onClick={() => room.go('time')}>What changed</button>}
            {(['up', 'down'] as const).map(rating => (
              <button key={rating} className="rate" aria-pressed={message.rating === rating} onClick={() => rate(rating)}
                aria-label={rating === 'up' ? 'Helpful' : 'Not right'} title={rating === 'up' ? 'Helpful' : 'Not right'}><Icon name={rating} /></button>
            ))}
          </div>
          {asking && (
            <form className="wrong" onSubmit={event => { event.preventDefault(); const note = String(new FormData(event.currentTarget).get('note')).trim(); note ? rate('down', note) : setAsking(false) }}>
              <input className="f" name="note" maxLength={500} autoFocus aria-label="What was wrong?" placeholder="What was wrong? (optional)" />
              <button className="btn">Send</button>
            </form>
          )}
          {showSearch && result.trace && <HowItSearched result={result} question={message.question} />}
          {newest && !!result.next_questions?.length && <ul className="next" aria-label="Ask next">
            {result.next_questions.map(q => <li key={q}><button dir={direction(q)} onClick={() => onAsk(q)}><Icon name="ask" />{q}</button></li>)}
          </ul>}
        </>
      )}
    </section>
  )
}

function HowItSearched({ result, question }: { result: Answer; question: string }) {
  const { user } = useRoom()
  const trace = result.trace!
  const used = result.sources.filter(s => s.cited).length
  return (
    <ol className="pane rec">
      {trace.query !== question && <li><b>Question</b><span>Searched as: {trace.query}</span></li>}
      <li><b>Rooms</b><div className="rooms">
        <span className="open">{TEAMS[user.team_id].name}</span>{trace.collections.includes('shared') && <span className="open">Shared overview</span>}
        {others(user.team_id).map(id => <span className="shut" key={id}>{TEAMS[id].name}, never opened</span>)}
      </div></li>
      <li><b>Search</b><span>By meaning and by exact words: {trace.found} passages found</span></li>
      <li><b>Sort</b><span>Ranked again by relevance: the best {trace.kept} kept</span></li>
      <li><b>Read</b><span>{trace.documents.join('; ') || 'Nothing close enough was found'}. {result.answered
        ? `The answer uses ${used} of ${trace.documents.length}.` : 'None held the answer, so TeamMind said so instead of guessing.'}</span></li>
    </ol>
  )
}
