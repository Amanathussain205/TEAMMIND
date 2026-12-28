import { useEffect, useRef, useState, type FormEvent } from 'react'
import { createOrganization, forgotPassword, join, passwordLogin, setPassword, signUp, verifySignUp } from './api'
import { messageOf } from './context'
import { TEAM_IDS, TEAMS, vars } from './teams'
import { TeamTag } from './TeamTag'
import type { TeamId, User, Welcome } from './types'

/** `login` and `join` are the two doors. `code` follows `join` and `forgot`. `create` asks for what Google cannot tell. */
export type AccountStep = 'login' | 'join' | 'forgot' | 'code' | 'invited' | 'create'
export interface Ways { email: boolean; google: string | null }
export interface AccountStart { start: 'login' | 'join'; welcome?: Welcome; invited?: boolean; problem?: string }

const RESEND_SECONDS = 45
const GOOGLE_PAGE = 'teammind-google-page'
/** Which page someone left for Google. Read once when they come back. */
export function pageBeforeGoogle(): AccountStart {
  const page = sessionStorage.getItem(GOOGLE_PAGE)
  sessionStorage.removeItem(GOOGLE_PAGE)
  return page === 'join' || page === 'invited' ? { start: 'join', invited: page === 'invited' } : { start: 'login' }
}

/** Create an account or log in. New people prove their email once, by code or with Google. */
export function Account({ start, welcome, invited, problem: earlier, room, ways, onIn, onClose }: AccountStart & {
  room?: TeamId; ways: Ways; onIn: (user: User) => void; onClose: () => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [step, setStep] = useState<AccountStep>(welcome ? welcome.invitations.length ? 'invited' : 'create' : start)
  const [person, setPerson] = useState(welcome) // set once the email is proven
  const [team, setTeam] = useState<TeamId>(room ?? 'dev')
  const [email, setEmail] = useState('')
  const [name, setName] = useState(welcome?.name ?? '')
  const [password, setPasswordText] = useState('')
  const [visible, setVisible] = useState(false)
  const [organization, setOrganization] = useState('')
  const [reason, setReason] = useState<'join' | 'forgot'>('join') // why a code was sent
  const [loginId, setLoginId] = useState('')
  const [sent, setSent] = useState(true)
  const [code, setCode] = useState('')
  const [wait, setWait] = useState(0)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState(earlier ?? '')

  useEffect(() => { dialog.current?.showModal() }, [])
  useEffect(() => { dialog.current?.querySelector<HTMLElement>('input:not([type=radio]), input:checked')?.focus() }, [step])
  useEffect(() => {
    if (wait <= 0) return
    const timer = setTimeout(() => setWait(wait - 1), 1000)
    return () => clearTimeout(timer)
  }, [wait])

  const attempt = async (work: () => Promise<void>) => {
    if (busy) return
    setBusy(true); setProblem('')
    try { await work() } catch (error) { setProblem(messageOf(error)) }
    setBusy(false)
  }
  const go = (next: AccountStep) => {
    if (next === 'login' || next === 'forgot' || next === 'join') setPasswordText('')
    setStep(next); setProblem('')
  }
  const own = () => person?.name ? {} : { person: name.trim(), password }
  const askForCode = (why: 'join' | 'forgot') => attempt(async () => {
    const result = await (why === 'join' ? signUp : forgotPassword)(email, password)
    setReason(why); setLoginId(result.login_id); setSent(result.sent)
    setCode(''); setWait(RESEND_SECONDS); setStep('code')
  })
  const check = (value: string) => attempt(async () => {
    let proven: Welcome
    try {
      if (reason === 'forgot') return onIn(await setPassword(loginId, value, password))
      proven = await verifySignUp(loginId, value)
    } catch (error) { setCode(''); throw error }
    setPerson(proven)
    if (proven.invitations.length) return setStep('invited')
    setStep('create') // stays open only if something is missing or goes wrong
    if (organization) onIn(await createOrganization(organization, team, { person: name.trim(), password }))
  })
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (step === 'login') attempt(async () => onIn(await passwordLogin(email, password)))
    else if (step === 'join' || step === 'forgot') askForCode(step)
    else if (step === 'code') check(code)
    else if (step === 'create') attempt(async () => onIn(await createOrganization(organization, team, own())))
    else {
      const chosen = (event.nativeEvent as SubmitEvent).submitter?.getAttribute('value') || person!.invitations[0].id
      attempt(async () => onIn(await join(chosen, own())))
    }
  }

  const teams = (
    <fieldset className="mini">
      <legend>Your own team</legend>
      {TEAM_IDS.map(id => (
        <label key={id} style={vars({ '--t': TEAMS[id].c, '--b': TEAMS[id].bg, '--d': TEAMS[id].deep })}>
          <input type="radio" name="team" value={id} checked={team === id} onChange={() => setTeam(id)} />
          <span>{TEAMS[id].name}</span>
        </label>
      ))}
    </fieldset>
  )
  const nameField = <div><label htmlFor="name">Your name</label><input className="f" id="name" autoComplete="name" value={name} onChange={event => setName(event.target.value)} required minLength={2} maxLength={60} /></div>
  const emailField = <div><label htmlFor="email">Email</label><input className="f" id="email" type="email" autoComplete="email" value={email} onChange={event => setEmail(event.target.value)} required maxLength={254} /></div>
  const organizationField = <div><label htmlFor="organization">Organization name</label><input className="f" id="organization" autoComplete="organization" value={organization} onChange={event => setOrganization(event.target.value)} required minLength={2} maxLength={60} /></div>
  const isNew = step !== 'login'
  const passwordField = (
    <div>
      <label htmlFor="password">{isNew ? 'New password' : 'Password'}</label>
      <div className="secret">
        <input className="f" id="password" type={visible ? 'text' : 'password'} autoComplete={isNew ? 'new-password' : 'current-password'} value={password}
          onChange={event => setPasswordText(event.target.value)} required minLength={isNew ? 10 : 1} maxLength={128} aria-describedby={isNew ? 'rule' : undefined} />
        <button type="button" aria-pressed={visible} aria-label="Show password" onClick={() => setVisible(!visible)}>{visible ? 'Hide' : 'Show'}</button>
      </div>
      {isNew && <p className="mut sm" id="rule">At least 10 characters.</p>}
    </div>
  )
  const door = step === 'login' || step === 'join'
  const hello = person?.name ? `Welcome, ${person.name}` : 'Welcome to TeamMind'
  const title = { login: 'Log in', join: invited ? 'Join your team' : 'Create your account', forgot: 'Choose a new password', code: sent ? 'Check your email' : 'Enter your code', invited: hello, create: hello }[step]
  const tint = step === 'invited' ? TEAMS[person!.invitations[0].team_id].c : step === 'create' || (step === 'join' && !invited) ? TEAMS[team].c : '#f6f3ec'
  const action = { login: 'Log in', join: 'Create account', forgot: 'Send me a code', create: 'Create organization', code: '', invited: '' }[step]

  return (
    <dialog ref={dialog} id="account" aria-labelledby="account-title" onClose={onClose} className={step} style={vars({ '--c': tint })}
      onMouseDown={event => { if (event.target === dialog.current && step === 'login') dialog.current?.close() }}>
      <form onSubmit={submit} key={step}>
        <i className="lamp" aria-hidden="true" />
        <button type="button" className="shut" aria-label="Close" onClick={() => dialog.current?.close()}>✕</button>
        <h2 id="account-title">{title}</h2>

        {door && <>
          {step === 'join' && invited && <p className="mut">Create your account with the email address that was invited. Your admin has already chosen your team.</p>}
          {ways.google && <a className="btn google" href={ways.google} onClick={() => sessionStorage.setItem(GOOGLE_PAGE, step === 'join' && invited ? 'invited' : step)}><GoogleMark />Continue with Google</a>}
          {ways.google && ways.email && <p className="or"><span>or with email</span></p>}
          {!ways.email && !ways.google && <p className="mut">Nobody can log in right now. Please try again later.</p>}
        </>}
        {step === 'login' && ways.email && <>{emailField}{passwordField}</>}
        {step === 'join' && ways.email && <>
          <div className="pair">{nameField}{emailField}</div>
          {invited ? passwordField : <><div className="pair">{organizationField}{passwordField}</div>{teams}</>}
        </>}
        {step === 'forgot' && <>
          <p className="mut">We send a code to your email, to make sure that it is you.</p>
          {emailField}{passwordField}
        </>}
        {step === 'code' && <>
          {sent ? <p className="mut">We sent a 6-digit code to <b>{email}</b>. It works for 10 minutes. Not in your inbox? Look in spam, or search your mail for “TeamMind code”.</p>
            : <p className="mut">No email was sent, because no mail account is connected yet. The code is in the terminal where the server runs.</p>}
          <input className="code" aria-label="6-digit code" value={code} inputMode="numeric" autoComplete="one-time-code" maxLength={6} required readOnly={busy}
            onChange={event => { const next = event.target.value.replace(/\D/g, '').slice(0, 6); setCode(next); if (next.length === 6) check(next) }} />
        </>}
        {step === 'invited' && <>
          {person!.invitations.map(i => (
            <section className="invited" key={i.id}>
              <p className="mut">{i.invited_by} invited you to join</p>
              <p className="org">{i.organization}</p>
              <p className="row"><TeamTag team={i.team_id} /><span className="mut">{i.role === 'lead' ? 'You will be the team lead' : 'You will see only this team’s documents'}</span></p>
              <button className="btn go" value={i.id} disabled={busy}>{busy ? 'One moment…' : `Join the ${TEAMS[i.team_id].name} team`}</button>
            </section>))}
          <button type="button" className="btn" disabled={busy} onClick={() => go('create')}>No, create my own organization</button>
        </>}
        {step === 'create' && <>
          {invited && !person!.invitations.length && <p className="problem">There is no open invitation for {person!.email}. {person!.can_be_invited
            ? 'Ask your admin to invite exactly this address.' : 'Create your account with this address and a password instead of Google.'}</p>}
          <p className="mut">Create your organization. You become its admin and invite the others.</p>
          {organizationField}{teams}
        </>}

        {problem && <p role="alert">{problem}</p>}
        {action && (!door || ways.email) && <button className="btn go" disabled={busy}>{busy ? 'One moment…' : action}</button>}
        {step === 'code' && <div className="row ends">
          <button type="button" className="link" disabled={busy || wait > 0} onClick={() => askForCode(reason)}>{wait > 0 ? `New code in ${wait}s` : 'Send a new code'}</button>
          <button type="button" className="link" onClick={() => { setStep(reason); setProblem('') }}>Change details</button>
        </div>}
        {step === 'login' && ways.email && <p className="swap"><button type="button" className="link" onClick={() => go('forgot')}>Forgot password?</button></p>}
        {step === 'login' && <p className="swap">New here? <button type="button" className="link" onClick={() => go('join')}>Create an account</button></p>}
        {step === 'join' && <p className="swap">Already have an account? <button type="button" className="link" onClick={() => go('login')}>Log in</button></p>}
        {step === 'forgot' && <p className="swap"><button type="button" className="link" onClick={() => go('login')}>Back to log in</button></p>}
        {step === 'create' && person!.invitations.length > 0 && <button type="button" className="link" onClick={() => go('invited')}>Back to the invitation</button>}
        {step === 'invited' && <p className="mut sm">One email address belongs to one organization and one team. Only an admin can change your team later.</p>}
        {(step === 'join' || step === 'create' || step === 'invited') && <p className="mut sm">The people in your organization can see your name and email address. <a href="/privacy.html" target="_blank">Privacy</a></p>}
      </form>
    </dialog>
  )
}

const GoogleMark = () => (
  <svg width="20" height="20" viewBox="0 0 48 48" aria-hidden="true">
    <path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z" />
    <path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z" />
    <path fill="#FBBC05" d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z" />
    <path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z" />
  </svg>
)
