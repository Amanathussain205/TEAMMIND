import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { get, session } from './api'
import { RoomContext, type Room, type View } from './context'
import { SignIn } from './SignIn'
import { TEAMS, others, vars } from './teams'
import type { Gap, TeamId, TeamRequest, User } from './types'
import { Ask, emptyChat, type Chat } from './views/Ask'
import { Compare } from './views/Compare'
import { Documents } from './views/Documents'
import { Gaps } from './views/Gaps'
import { Profile } from './views/Profile'
import { Requests } from './views/Requests'
import { ThenAndNow } from './views/ThenAndNow'

const PAGES: [View, string][] = [['ask', 'Ask'], ['compare', 'Compare'], ['time', 'Then and now'], ['docs', 'Documents'],
  ['gaps', 'Gaps'], ['requests', 'Requests'], ['profile', 'Team profile']]

/** Plays a CSS animation again, even if it is still running. */
function replay(element: HTMLElement | null, name: string) {
  if (!element) return
  element.classList.remove(name)
  void element.offsetWidth
  element.classList.add(name)
}

export function App() {
  const [who, setWho] = useState<{ user: User; demo: boolean } | null>(null)
  const [ready, setReady] = useState(!session.token)
  const [note, setNote] = useState('')

  useEffect(() => session.onEnd(() => { setWho(null); setNote('Your visit has ended. Please sign in again.') }), [])
  useEffect(() => { // a reload keeps you in your room
    if (!session.token) return
    Promise.all([get<User>('/auth/me'), get<{ demo: boolean }>('/auth/demo')])
      .then(([user, { demo }]) => setWho({ user, demo }), () => {}).finally(() => setReady(true))
  }, [])

  if (!ready) return null
  if (!who) return <SignIn note={note} onIn={(user, demo) => { setNote(''); setWho({ user, demo }) }} />
  // The demo keeps its login when someone changes person, so the visitor stays in their own private space.
  const leave = () => { if (!who.demo) session.clear(); setWho(null) }
  return <TeamRoom key={who.user.user_id} {...who} onLeave={leave} />
}

function TeamRoom({ user, demo, onLeave }: { user: User; demo: boolean; onLeave: () => void }) {
  const team = TEAMS[user.team_id]
  const [view, setView] = useState<View>('ask')
  const [chat, setChat] = useState<Chat>(emptyChat)
  const [carry, setCarry] = useState<{ question: string; team?: TeamId }>({ question: '' })
  const [counts, setCounts] = useState({ gaps: 0, requests: 0 })
  const [message, setMessage] = useState('')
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
    Promise.all([get<Gap[]>('/gaps'), get<TeamRequest[]>('/requests')]).then(([gaps, requests]) => setCounts({
      gaps: gaps.filter(gap => gap.status === 'open').length,
      requests: requests.filter(r => r.to_team === user.team_id && r.status === 'waiting').length,
    }), () => {})
  }, [user.team_id])
  useEffect(refreshCounts, [refreshCounts])

  const room: Room = useMemo(() => ({
    user, demo, toast, refreshCounts,
    sweep: () => replay(beam.current, 'run'),
    // Both walls light up: which other team might know the answer is never revealed.
    hitWalls: () => walls.current?.querySelectorAll<HTMLElement>('.wall').forEach(wall => replay(wall, 'hit')),
    go: next => { setView(next); main.current?.focus({ preventScroll: true }) },
    askTeam: (question, to) => { setCarry({ question, team: to }); setView('requests') },
  }), [user, demo, toast, refreshCounts])
  useEffect(() => { room.sweep() }, [room])
  useEffect(() => { // on a phone the menu scrolls sideways: keep the open page in sight
    if (innerWidth <= 820) document.querySelector('#menu [aria-current]')?.scrollIntoView({ inline: 'center', block: 'nearest' })
  }, [view])

  const badge = (page: View) => page === 'gaps' ? counts.gaps : page === 'requests' ? counts.requests : 0
  return (
    <RoomContext value={room}>
      <div id="app" ref={walls} style={vars({ '--c': team.c, '--bg': team.bg, '--deep': team.deep })}>
        <div id="room">
          <div id="lamp" /><div id="beam" ref={beam} />
          <nav id="menu" aria-label="Main">
            <p className="brand">TeamMind</p>
            {PAGES.map(([page, name]) => (
              <button key={page} className="n" aria-current={view === page ? 'page' : undefined} onClick={() => { setCarry({ question: '' }); room.go(page) }}>
                {name}{badge(page) > 0 && <i aria-label={`${badge(page)} open`}>{badge(page)}</i>}
              </button>
            ))}
            <div id="me"><b>{user.name}</b><span className="mut sm">{team.name} team</span><button onClick={onLeave}>{demo ? 'Change person' : 'Sign out'}</button></div>
          </nav>
          <main id="main" ref={main} tabIndex={-1} className={view === 'ask' ? 'ask' : ''}>
            {view === 'ask' && <Ask chat={chat} setChat={setChat} />}
            {view === 'compare' && <Compare />}
            {view === 'time' && <ThenAndNow />}
            {view === 'docs' && <Documents />}
            {view === 'gaps' && <Gaps />}
            {view === 'requests' && <Requests key={carry.question + carry.team} carry={carry} />}
            {view === 'profile' && <Profile />}
          </main>
        </div>
        {others(user.team_id).map(id => (
          <button key={id} className="wall" style={vars({ '--w': TEAMS[id].c })} onClick={() => room.askTeam('', id)}
            aria-label={`${TEAMS[id].name} is sealed. Ask them through the glass.`}><span>{TEAMS[id].name}, sealed</span></button>
        ))}
      </div>
      <div id="toast" role="status" className={message ? 'on' : ''}>{message}</div>
    </RoomContext>
  )
}
