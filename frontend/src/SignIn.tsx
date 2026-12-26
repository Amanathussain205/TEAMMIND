import { useEffect, useRef, useState } from 'react'
import { demoLogin, get, passwordLogin } from './api'
import { messageOf } from './context'
import { TEAM_IDS, TEAMS, vars } from './teams'
import type { TeamId, User } from './types'

interface Demo { demo: boolean; people: User[] }

/** The opening: three glass rooms. Choose a room, then a person (demo) or sign in with a password. */
export function SignIn({ onIn, note }: { onIn: (user: User, demo: boolean) => void; note: string }) {
  const [demo, setDemo] = useState<Demo | null>(null)
  const [team, setTeam] = useState<TeamId | null>(null)
  const [problem, setProblem] = useState(note)
  const [busy, setBusy] = useState(false)
  const [flat, setFlat] = useState(false) // no 3D graphics: show the three doors instead
  const canvas = useRef<HTMLCanvasElement>(null)
  const tags = useRef<HTMLElement>(null)
  const scene = useRef<{ leave: () => void; destroy: () => void } | null>(null)
  const panel = useRef<HTMLDivElement>(null)

  useEffect(() => { get<Demo>('/auth/demo').then(setDemo, error => setProblem(messageOf(error))) }, [])
  useEffect(() => {
    let gone = false
    import('./rooms/scene').then(({ mountRooms }) => {
      if (!gone) scene.current = mountRooms({ canvas: canvas.current!, tags: tags.current!, onEnter: setTeam })
    }).catch(() => { if (!gone) setFlat(true) })
    return () => { gone = true; scene.current?.destroy(); scene.current = null }
  }, [])
  useEffect(() => { if (team) panel.current?.querySelector<HTMLElement>('button.btn, input')?.focus({ preventScroll: true }) }, [team])

  const back = () => { setTeam(null); setProblem(''); scene.current?.leave() }
  const enter = async (login: () => Promise<User>) => {
    setBusy(true); setProblem('')
    try { onIn(await login(), demo?.demo ?? false) } catch (error) { setProblem(messageOf(error)); setBusy(false) }
  }
  const people = demo?.people.filter(person => person.team_id === team) ?? []

  const choose = team && (
    <div id="who" ref={panel} style={vars({ '--c': TEAMS[team].c })}>
      <h2>{demo?.demo ? `Step into the ${TEAMS[team].name} room as` : `Sign in to the ${TEAMS[team].name} room`}</h2>
      {demo?.demo ? (
        <div className="row">{people.map(person => (
          <button key={person.user_id} className="btn" disabled={busy} onClick={() => enter(() => demoLogin(person.user_id))}>{person.name}</button>
        ))}</div>
      ) : (
        <form className="row" onSubmit={event => {
          event.preventDefault()
          const form = new FormData(event.currentTarget)
          enter(() => passwordLogin(String(form.get('username')), String(form.get('password'))))
        }}>
          <input className="f" name="username" autoComplete="username" placeholder="Username" aria-label="Username" required />
          <input className="f" name="password" type="password" autoComplete="current-password" placeholder="Password" aria-label="Password" required />
          <button className="btn go" disabled={busy}>Sign in</button>
        </form>
      )}
      <button className="link" onClick={back}>All rooms</button>
      {problem && <p role="alert">{problem}</p>}
    </div>
  )

  if (flat) return (
    <div id="in">
      <header><p className="brand">TeamMind</p><h1>Which room is yours?</h1><p>You only ever see your own team’s documents.</p></header>
      {choose || <div id="doors">{TEAM_IDS.map(id => (
        <section className="door" key={id} style={vars({ '--c': TEAMS[id].c, '--bg': TEAMS[id].bg, '--deep': TEAMS[id].deep })}>
          <h2>{TEAMS[id].name}</h2><div className="row"><button className="btn" onClick={() => setTeam(id)}>Open</button></div>
        </section>))}</div>}
      <footer>The company, its people and its documents are fictional.</footer>
    </div>
  )
  return (
    <div id="rooms" onKeyDown={event => { if (event.key === 'Escape' && team) back() }}>
      <canvas ref={canvas} aria-hidden="true" />
      <header className={team ? 'off' : ''}>
        <p className="brand">TeamMind</p>
        <h1>Every team’s knowledge, sealed behind its own glass</h1>
        <p>TeamMind answers from your team’s documents and never searches another team’s. Step into a room and ask.</p>
        {problem && !team && <p role="alert">{problem}</p>}
      </header>
      <nav ref={tags} aria-label="Team rooms" />
      {choose}
      <footer>The company, its people and its documents are fictional.</footer>
    </div>
  )
}
