import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { get, remove, session } from './api'
import { messageOf, RoomContext, type Room, type View } from './context'
import { Confirm, type Question } from './Dialogs'
import { Finder } from './Finder'
import { Icon } from './icons'
import { Invited } from './Invited'
import { Reader, type ReadRequest } from './Reader'
import { SignIn } from './SignIn'
import { TEAMS, others, vars } from './teams'
import type { ChatSummary, Conflict, Gap, TeamId, TeamRequest, User } from './types'
import { Ask, ChatList, emptyChat, loadChat, type Chat } from './views/Ask'
import { Compare } from './views/Compare'
import { Documents } from './views/Documents'
import { Gaps } from './views/Gaps'
import { People } from './views/People'
import { Profile } from './views/Profile'
import { Requests } from './views/Requests'
import { ThenAndNow } from './views/ThenAndNow'

const PAGES: [View, string][] = [['ask', 'Ask'], ['compare', 'Compare'], ['time', 'Then and now'], ['docs', 'Documents'],
  ['gaps', 'Gaps'], ['requests', 'Requests'], ['people', 'People'], ['profile', 'Team profile']]

/** Plays a CSS animation again, even if it is still running. */
function replay(element: HTMLElement | null, name: string) {
  if (!element) return
  element.classList.remove(name)
  void element.offsetWidth
  element.classList.add(name)
}

export function App() {
  const [who, setWho] = useState<{ user: User; personal: boolean } | null>(null)
  const [ready, setReady] = useState(!session.token)
  const [note, setNote] = useState('')
  const become = useCallback((user: User) => setWho(now => now && { ...now, user }), [])

  useEffect(() => session.onEnd(() => { setWho(null); setNote('Your visit has ended, or an admin changed your team. Please sign in again.') }), [])
  useEffect(() => { // a reload keeps you in your room
    if (!session.token) return
    Promise.all([get<User>('/auth/me'), get<{ accounts: boolean }>('/auth/options')])
      .then(([user, { accounts }]) => setWho({ user, personal: accounts }), () => {}).finally(() => setReady(true))
  }, [])

  if (!ready) return null
  if (!who) return <SignIn note={note} onIn={(user, personal) => { setNote(''); setWho({ user, personal }) }} />
  const leave = (message = '') => { session.clear(); setNote(message); setWho(null) }
  return <TeamRoom key={who.user.user_id + who.user.team_id} {...who} onMove={become} onLeave={leave} />
}

function TeamRoom({ user, personal, onMove, onLeave }: { user: User; personal: boolean; onMove: (user: User) => void; onLeave: (note?: string) => void }) {
  const team = TEAMS[user.team_id]
  const [view, setView] = useState<View>('ask')
  const [chat, setChat] = useState<Chat>(emptyChat)
  const [carry, setCarry] = useState<{ question: string; team?: TeamId }>({ question: '' })
  const [chatKey, setChatKey] = useState(0) // a new key gives the chat page a fresh start and stops a running answer
  const [asked, setAsked] = useState('') // a question sent from another page
  const [chats, setChats] = useState<ChatSummary[]>([])
  const [reading, setReading] = useState<ReadRequest | null>(null)
  const [finding, setFinding] = useState(false)
  const [counts, setCounts] = useState({ gaps: 0, requests: 0, conflicts: 0 })
  const [message, setMessage] = useState('')
  const [question, setQuestion] = useState<Question | null>(null)
  const beam = useRef<HTMLDivElement>(null)
  const walls = useRef<HTMLDivElement>(null)
  const main = useRef<HTMLElement>(null)
  const timer = useRef(0)

  const toast = useCallback((text: string) => {
    setMessage(text)
    clearTimeout(timer.current)
    timer.current = window.setTimeout(() => setMessage(''), 4500)
  }, [])
  const refreshCounts = useCallback(() => {
    Promise.all([get<Gap[]>('/gaps'), get<TeamRequest[]>('/requests'), get<{ result: { conflicts: Conflict[] } | null }>('/insights/conflicts')]).then(([gaps, requests, check]) => setCounts({
      gaps: gaps.filter(gap => gap.status === 'open').length,
      requests: requests.filter(r => r.to_team === user.team_id && r.status === 'waiting').length,
      conflicts: check.result?.conflicts.filter(c => !c.decided).length ?? 0,
    }), () => {})
  }, [user.team_id])
  useEffect(refreshCounts, [refreshCounts])
  const refreshChats = useCallback(() => { get<ChatSummary[]>('/chats').then(setChats, () => {}) }, [])
  useEffect(refreshChats, [refreshChats])
  useEffect(() => {
    const keys = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') { event.preventDefault(); setFinding(true) }
    }
    addEventListener('keydown', keys)
    return () => removeEventListener('keydown', keys)
  }, [])

  const show = useCallback((next: Chat) => { setAsked(''); setChat(next); setChatKey(n => n + 1); setView('ask') }, [])
  const room: Room = useMemo(() => ({
    user, personal, toast, refreshCounts, counts, chats, refreshChats, read: setReading,
    ask: question => { setAsked(question); setView('ask') },
    newChat: () => show(emptyChat),
    openChat: id => { loadChat(id).then(show, error => toast(messageOf(error))) },
    forgetChat: id => setQuestion({
      title: 'Delete this chat?', text: 'Its questions and answers are deleted for good.', action: 'Delete chat',
      onYes: () => { remove(`/chats/${id}`).then(() => { refreshChats(); setChat(now => now.id === id ? emptyChat : now) }, error => toast(messageOf(error))) },
    }),
    confirm: setQuestion, become: onMove, leave: onLeave,
    sweep: () => replay(beam.current, 'run'),
    // Both walls light up: which other team might know the answer is never revealed.
    hitWalls: () => walls.current?.querySelectorAll<HTMLElement>('.wall').forEach(wall => replay(wall, 'hit')),
    go: next => { setView(next); main.current?.focus({ preventScroll: true }) },
    askTeam: (question, to) => { setCarry({ question, team: to }); setView('requests') },
  }), [user, personal, toast, refreshCounts, counts, chats, refreshChats, show, onMove, onLeave])
  useEffect(() => { replay(beam.current, 'run') }, [])
  useEffect(() => { // on a phone the menu scrolls sideways: keep the open page in sight
    if (innerWidth <= 820) document.querySelector('#menu [aria-current]')?.scrollIntoView({ inline: 'center', block: 'nearest' })
  }, [view])

  const pages = personal ? PAGES : PAGES.filter(([page]) => page !== 'people') // the demo company has no admin
  const badge = (page: View) => page === 'gaps' ? counts.gaps : page === 'requests' ? counts.requests : page === 'docs' ? counts.conflicts : 0
  return (
    <RoomContext value={room}>
      <div id="app" ref={walls} style={vars({ '--c': team.c, '--bg': team.bg, '--deep': team.deep })}>
        <div id="room">
          <div id="lamp" /><div id="beam" ref={beam} />
          <nav id="menu" aria-label="Main">
            <p className="brand">TeamMind</p>
            <button className="find" onClick={() => setFinding(true)} aria-keyshortcuts="Control+K"><Icon name="search" /><span>Search</span><kbd>Ctrl K</kbd></button>
            {pages.map(([page, name]) => (
              <button key={page} className="n" aria-current={view === page ? 'page' : undefined} onClick={() => { setCarry({ question: '' }); room.go(page) }}>
                {name}{badge(page) > 0 && <i aria-label={`${badge(page)} open`}>{badge(page)}</i>}
              </button>
            ))}
            <div id="recent"><ChatList current={chat.id} started={chat.messages.length > 0} /></div>
            <div id="me"><b>{user.name}</b><span className="mut sm">{team.name} team{user.organization && <><br /><span className="my-org">{user.organization}</span></>}</span><button onClick={() => onLeave()}>Sign out</button></div>
          </nav>
          <main id="main" ref={main} tabIndex={-1} className={view === 'ask' ? 'ask' : ''}>
            {view === 'ask' && <Ask key={chatKey} chat={chat} setChat={setChat} asked={asked} onAsked={() => setAsked('')} />}
            {view === 'compare' && <Compare />}
            {view === 'time' && <ThenAndNow />}
            {view === 'docs' && <Documents />}
            {view === 'gaps' && <Gaps />}
            {view === 'requests' && <Requests key={carry.question + carry.team} carry={carry} />}
            {view === 'people' && <People />}
            {view === 'profile' && <Profile />}
          </main>
        </div>
        {others(user.team_id).map(id => (
          <button key={id} className="wall" style={vars({ '--w': TEAMS[id].c })} onClick={() => room.askTeam('', id)}
            aria-label={`${TEAMS[id].name} is sealed. Ask them through the glass.`}><span>{TEAMS[id].name}, sealed</span></button>
        ))}
        {finding && <Finder pages={pages} chats={chats} onPage={room.go} onChat={room.openChat} onRead={room.read} onAsk={room.ask} onClose={() => setFinding(false)} />}
        {reading && <Reader request={reading} onClose={() => setReading(null)} />}
        {personal && <Invited mine={user.organization} />}
        {question && <Confirm question={question} onClose={() => setQuestion(null)} />}
      </div>
      <div id="toast" role="status" className={message ? 'on' : ''}>{message}</div>
    </RoomContext>
  )
}
