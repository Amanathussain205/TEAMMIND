import { useEffect, useRef, useState } from 'react'
import { Account, pageBeforeGoogle, type AccountStart, type Ways } from './Account'
import { get, googleLogin, passwordLogin, session } from './api'
import { messageOf } from './context'
import { TEAM_IDS, TEAMS, vars } from './teams'
import type { TeamId, User } from './types'

interface Options extends Partial<Ways> { accounts: boolean }

// Back from Google: the address ends in #google or #google-failed. An older visit in this tab ends here.
let fromGoogle = location.hash.startsWith('#google') ? location.hash : ''
if (fromGoogle) { session.clear(); history.replaceState(null, '', location.pathname) }

// From the button in an invitation email: open the page to create an account at once.
let fromInvitation = location.hash === '#invited'
if (fromInvitation) history.replaceState(null, '', location.pathname)

/** The opening: three glass rooms. Every way in needs an account; a room only preselects the team. */
export function SignIn({ onIn, note }: { onIn: (user: User, isPublic: boolean) => void; note: string }) {
  const [options, setOptions] = useState<Options | null>(null)
  const [team, setTeam] = useState<TeamId | null>(null)
  const [problem, setProblem] = useState(note)
  const [busy, setBusy] = useState(false)
  const [flat, setFlat] = useState(false) // no 3D graphics: show the three doors instead
  const [account, setAccount] = useState<AccountStart | null>(fromInvitation ? { start: 'join', invited: true } : null)
  const canvas = useRef<HTMLCanvasElement>(null)
  const tags = useRef<HTMLElement>(null)
  const scene = useRef<{ leave: () => void; destroy: () => void } | null>(null)
  const panel = useRef<HTMLDivElement>(null)

  useEffect(() => { get<Options>('/auth/options').then(setOptions, error => setProblem(messageOf(error))) }, [])
  useEffect(() => {
    if (fromGoogle) {
      const page = pageBeforeGoogle()
      if (fromGoogle === '#google') googleLogin(page.start === 'join' ? 'signup' : 'login').then(
        ({ user, welcome }) => { if (user) onIn(user, true); else setAccount({ ...page, welcome }) },
        error => setAccount({ ...page, problem: messageOf(error) })) // the message belongs to the page they came from
      else setAccount({ ...page, problem: 'Signing in with Google did not work. Please try again.' })
    }
    fromGoogle = ''
    fromInvitation = false
  }, [])
  useEffect(() => {
    let gone = false
    import('./rooms/scene').then(({ mountRooms }) => {
      if (!gone) scene.current = mountRooms({ canvas: canvas.current!, tags: tags.current!, onEnter: setTeam })
    }).catch(() => { if (!gone) setFlat(true) })
    return () => { gone = true; scene.current?.destroy(); scene.current = null }
  }, [])
  useEffect(() => { if (team) panel.current?.querySelector<HTMLElement>('input')?.focus({ preventScroll: true }) }, [team])

  const back = () => { setAccount(null); setTeam(null); setProblem(''); scene.current?.leave() }
  const enter = async (login: () => Promise<User>) => {
    setBusy(true); setProblem('')
    try { onIn(await login(), false) } catch (error) { setProblem(messageOf(error)); setBusy(false) }
  }
  const canJoin = Boolean(options?.email || options?.google)
  const open = (start: 'login' | 'join') => { setProblem(''); setAccount({ start }) }
  // On the public site a chosen room leads to the account window, with that team already selected.
  const shown = account ?? (options?.accounts && team ? { start: canJoin ? 'join' as const : 'login' as const } : null)

  const choose = team && options && !options.accounts && (
    <div id="who" ref={panel} style={vars({ '--c': TEAMS[team].c })}>
      <h2>Sign in to the {TEAMS[team].name} room</h2>
      <form className="row" onSubmit={event => {
        event.preventDefault()
        const form = new FormData(event.currentTarget)
        enter(() => passwordLogin(String(form.get('username')), String(form.get('password'))))
      }}>
        <input className="f" name="username" autoComplete="username" placeholder="Username" aria-label="Username" required />
        <input className="f" name="password" type="password" autoComplete="current-password" placeholder="Password" aria-label="Password" required />
        <button className="btn go" disabled={busy}>Sign in</button>
      </form>
      <button className="link" onClick={back}>All rooms</button>
      {problem && <p role="alert">{problem}</p>}
    </div>
  )
  const entry = options?.accounts && <>
    <a id="privacy" href="/privacy.html">Privacy</a>
    <div id="entry">
      <button className="btn" onClick={() => open('login')}>Log in</button>
      {canJoin && <button className="btn go" onClick={() => open('join')}>Create account</button>}
    </div>
    {shown && <Account {...shown} room={team ?? undefined} ways={{ email: options.email ?? false, google: options.google ?? null }} onIn={user => onIn(user, true)} onClose={back} />}
  </>

  if (flat) return (
    <div id="in">
      <header><p className="brand">TeamMind</p><h1>Which room is yours?</h1><p>You only ever see your own team’s documents.</p>{problem && !team && <p role="alert">{problem}</p>}</header>
      {entry}
      {choose || <div id="doors">{TEAM_IDS.map(id => (
        <section className="door" key={id} style={vars({ '--c': TEAMS[id].c, '--bg': TEAMS[id].bg, '--deep': TEAMS[id].deep })}>
          <h2>{TEAMS[id].name}</h2><div className="row"><button className="btn" onClick={() => setTeam(id)}>Open</button></div>
        </section>))}</div>}
    </div>
  )
  return (
    <div id="rooms" onKeyDown={event => { if (event.key === 'Escape' && choose) back() }}>
      <canvas ref={canvas} aria-hidden="true" />
      <header className={team ? 'off' : ''}>
        <p className="brand">TeamMind</p>
        <h1>Every team’s knowledge, sealed behind its own glass</h1>
        <p>TeamMind answers from your team’s documents and never searches another team’s. <span className="more">{options?.accounts ? 'Create your organization, add your team’s documents and ask.' : 'Step into a room and ask.'}</span></p>
        {problem && !team && <p role="alert">{problem}</p>}
      </header>
      {entry}
      <nav ref={tags} aria-label="Team rooms" />
      {choose}
    </div>
  )
}
