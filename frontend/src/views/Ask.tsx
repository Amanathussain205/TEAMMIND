import { useEffect, useRef, useState, type Dispatch, type SetStateAction } from 'react'
import { AnswerText } from '../AnswerText'
import { askQuestion, downloadWord, get, post, remove } from '../api'
import { messageOf, useAction, useRoom } from '../context'
import { fromSource, Paper } from '../Paper'
import { others, TEAMS } from '../teams'
import type { Answer, ChatSummary, Message, Source, TeamId } from '../types'
import { useRecorder } from '../useRecorder'

export interface Chat { id: number | null; messages: Message[] }
export const emptyChat: Chat = { id: null, messages: [] }

const EXAMPLES: Record<TeamId, string[]> = {
  dev: ['Why was SS-1207 classified as P2 rather than P1?', 'Has v3.3 actually been released?', 'When is the v4.0 release-candidate review now scheduled?'],
  sales: ['What would Green Valley Superstore pay for Pro, monthly and yearly?', 'Prepare me for a call with Al-Noor Mart', 'Write a follow-up email to Green Valley Superstore'],
  social: ['Can we still use #DukaanSmart?', 'How many Instagram posts per week should we publish?', 'Write a LinkedIn post about the Dukaan Digital campaign'],
}
const ABOUT_CHANGE = /\b(still|changed?|changes|previous(ly)?|before|old|used to|earlier|anymore|now)\b/i
let nextKey = 1

export function Ask({ chat, setChat }: { chat: Chat; setChat: Dispatch<SetStateAction<Chat>> }) {
  const room = useRoom()
  const { user, toast } = room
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
        if (event.type === 'step') { update({ step: event.step }); if (event.step === 'search') room.sweep() }
        else if (event.type === 'text') update(m => ({ text: m.text + event.text }))
        else if (event.type === 'error') { update({ error: event.message }); finished = true }
        else {
          finished = true
          setChat(now => ({ ...now, id: event.chat_id }))
          update({ id: event.message_id, result: event.result, text: event.result.answer })
          if (!event.result.answered) { room.hitWalls(); room.refreshCounts() }
          else if (innerWidth > 1080) setSource(event.result.sources.find(s => s.cited) ?? null)
        }
      }
      if (!finished) update({ error: 'The answer was cut off. Please ask again.' })
    } catch (error) {
      if (!control.signal.aborted) update({ error: messageOf(error) })
    } finally {
      if (running.current === control) running.current = null
    }
  }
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
          <PastChats current={chat} busy={busy} onOpen={next => { setChat(next); setSource(null); follow.current = true }} />
          {chat.messages.length === 0 && (
            <>
              <h1>What do you need, {user.name.split(' ')[0]}?</h1>
              <p className="lead">Answers come only from {TEAMS[user.team_id].name} documents and the shared company overview.</p>
              <div className="sug">{EXAMPLES[user.team_id].map(q => <button key={q} onClick={() => ask(q)}>{q}</button>)}</div>
            </>
          )}
          {chat.messages.map(message => (
            <Exchange key={message.key} message={message} source={source}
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
          {recorder.recording ? 'Done' : <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 11a7 7 0 0 0 14 0M12 18v3" /></svg>}
        </button>
        {busy ? <button type="button" className="btn" onClick={stopAnswer}>Stop</button> : <button className="btn go" disabled={!text.trim()}>Ask</button>}
      </form>
    </>
  )
}

function PastChats({ current, busy, onOpen }: { current: Chat; busy: boolean; onOpen: (chat: Chat) => void }) {
  const { busy: loading, run } = useAction()
  const [list, setList] = useState<ChatSummary[] | null>(null)
  const toggle = () => list ? setList(null) : run(async () => setList(await get<ChatSummary[]>('/chats')))
  const open = (id: number) => run(async () => {
    const saved = await get<{ id: number; messages: { id: number; question: string; result: Answer; rating: Message['rating'] }[] }>(`/chats/${id}`)
    onOpen({ id, messages: saved.messages.map(m => ({ ...m, key: nextKey++, text: m.result.answer })) })
    setList(null)
  })
  const forget = (id: number) => run(async () => {
    await remove(`/chats/${id}`)
    setList(await get<ChatSummary[]>('/chats'))
    if (current.id === id) onOpen(emptyChat)
  })
  return (
    <div className="past">
      <div className="row">
        <button className="link" onClick={toggle} aria-expanded={!!list} disabled={busy || loading}>Past chats</button>
        {current.messages.length > 0 && <button className="link" disabled={busy} onClick={() => { onOpen(emptyChat); setList(null) }}>New chat</button>}
      </div>
      {list && <ul className="pane">
        {list.length === 0 && <li className="mut">No chats yet. Only you can see your chats.</li>}
        {list.map(chat => (
          <li key={chat.id}>
            <button onClick={() => open(chat.id)} dir="auto">{chat.title}</button>
            <button className="x" aria-label={`Delete chat: ${chat.title}`} onClick={() => forget(chat.id)}>×</button>
          </li>))}
      </ul>}
    </div>
  )
}

const STEPS = { understand: 'Reading your question', search: 'Searching your documents', read: 'Reading the best documents' }

function Exchange({ message, source, onSource, onRate }: {
  message: Message; source: Source | null; onSource: (source: Source) => void; onRate: (rating: 'up' | 'down' | null) => void
}) {
  const room = useRoom()
  const { run } = useAction()
  const [showSearch, setShowSearch] = useState(false)
  const [asking, setAsking] = useState(false) // the small "what was wrong?" form
  const { result } = message
  const rate = (rating: 'up' | 'down', note = '') => run(async () => {
    const next = message.rating === rating && !note ? null : rating
    await post(`/messages/${message.id}/feedback`, { rating: next, note })
    onRate(next)
    setAsking(next === 'down' && !note)
    if (note) room.toast('Thank you. Your note is saved')
  })
  return (
    <section className="qa">
      <p className="u" dir="auto">{message.question}</p>
      {message.text && <AnswerText text={message.text} sources={result?.sources ?? []} open={source} onOpen={onSource} />}
      {message.error && <p className="problem" role="alert">{message.error}</p>}
      {!result && !message.error && <div className="waiting" role="status">{!message.text && STEPS[message.step ?? 'understand']}<div className="think" /></div>}
      {result && (
        <>
          <div className="row">
            {!result.answered && <>
              <button className="btn" onClick={() => room.go('gaps')}>See it in Gaps</button>
              <button className="btn" onClick={() => room.askTeam(result.trace?.query ?? message.question)}>Ask another team</button>
            </>}
            {result.answered && ABOUT_CHANGE.test(message.question) && <button className="btn" onClick={() => room.go('time')}>See what changed</button>}
            {result.answered && <button className="btn" onClick={() => run(() => downloadWord(message.id!))}>Save as Word</button>}
            <button className="btn" aria-expanded={showSearch} onClick={() => setShowSearch(!showSearch)}>{showSearch ? 'Hide' : 'Show'} how it searched</button>
            {(['up', 'down'] as const).map(rating => (
              <button key={rating} className="btn" aria-pressed={message.rating === rating} onClick={() => rate(rating)}>{rating === 'up' ? 'Helpful' : 'Not right'}</button>
            ))}
          </div>
          {asking && (
            <form className="wrong" onSubmit={event => { event.preventDefault(); const note = String(new FormData(event.currentTarget).get('note')).trim(); note ? rate('down', note) : setAsking(false) }}>
              <input className="f" name="note" maxLength={500} autoFocus aria-label="What was wrong?" placeholder="What was wrong? (optional)" />
              <button className="btn">Send</button>
            </form>
          )}
          {showSearch && result.trace && <HowItSearched result={result} question={message.question} />}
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
        <span className="open">{TEAMS[user.team_id].name}</span><span className="open">Shared overview</span>
        {others(user.team_id).map(id => <span className="shut" key={id}>{TEAMS[id].name}, never opened</span>)}
      </div></li>
      <li><b>Search</b><span>By meaning and by exact words: {trace.found} passages found</span></li>
      <li><b>Sort</b><span>Ranked again by relevance: the best {trace.kept} kept</span></li>
      <li><b>Read</b><span>{trace.documents.join('; ') || 'Nothing close enough was found'}. {result.answered
        ? `The answer uses ${used} of ${trace.documents.length}.` : 'None held the answer, so TeamMind said so instead of guessing.'}</span></li>
    </ol>
  )
}
