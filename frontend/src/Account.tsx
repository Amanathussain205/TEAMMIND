import { useEffect, useRef, useState, type FormEvent } from 'react'
import { createOrganization, join, passwordLogin, signUp, verifyCode, type NewAccount } from './api'
import { messageOf } from './context'
import { TEAM_IDS, TEAMS, vars } from './teams'
import { TeamTag } from './TeamTag'
import type { TeamId, User, Welcome } from './types'

export type AccountStep = 'login' | 'join' | 'code' | 'invited' | 'create'
export interface Ways { email: boolean; google: string | null }

const RESEND_SECONDS = 45
const nextFor = (person: Welcome): AccountStep => person.invitations.length ? 'invited' : 'create'

/** Log in, or prove an email (by code or with Google) and then join or create an organization. */
export function Account({ start, welcome, room, ways, onIn, onClose }: {
  start: 'login' | 'join'; welcome?: Welcome; room?: TeamId; ways: Ways; onIn: (user: User) => void; onClose: () => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [step, setStep] = useState<AccountStep>(welcome ? nextFor(welcome) : start)
  const [person, setPerson] = useState(welcome) // set once the email is proven
  const [team, setTeam] = useState<TeamId>(room ?? 'dev')
  const [form, setForm] = useState<NewAccount | null>(null) // kept in memory only, to send a new code
  const [signupId, setSignupId] = useState('')
  const [sent, setSent] = useState(true)
  const [code, setCode] = useState('')
  const [seen, setSeen] = useState(false)
  const [wait, setWait] = useState(0)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')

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
  const go = (next: AccountStep) => { setStep(next); setProblem(''); setSeen(false) }
  const sendCode = (account: NewAccount) => attempt(async () => {
    const result = await signUp(account)
    setSignupId(result.signup_id); setSent(result.sent)
    setForm(account); setCode(''); setWait(RESEND_SECONDS); setStep('code')
  })
  const check = (value: string) => attempt(async () => {
    try { const proven = await verifyCode(signupId, value); setPerson(proven); go(nextFor(proven)) } catch (error) { setCode(''); throw error }
  })
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    const text = (field: string) => String(data.get(field) ?? '')
    if (step === 'login') attempt(async () => onIn(await passwordLogin(text('email'), text('password'))))
    else if (step === 'join') sendCode({ name: text('name'), email: text('email'), password: text('password') })
    else if (step === 'code') check(code)
    else if (step === 'create') attempt(async () => onIn(await createOrganization(text('organization'), team)))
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
  const password = (
    <div>
      <label htmlFor="password">Password</label>
      <div className="secret">
        <input className="f" id="password" name="password" type={seen ? 'text' : 'password'} required maxLength={128}
          minLength={step === 'join' ? 10 : undefined} autoComplete={step === 'join' ? 'new-password' : 'current-password'}
          aria-describedby={step === 'join' ? 'rule' : undefined} />
        <button type="button" onClick={() => setSeen(!seen)} aria-pressed={seen} aria-label="Show password">{seen ? 'Hide' : 'Show'}</button>
      </div>
      {step === 'join' && <p className="mut sm" id="rule">At least 10 characters</p>}
    </div>
  )
  const byEmail = ways.email || !ways.google // without a mail account nobody can have a password yet
  const title = { login: 'Welcome back', join: 'Create your account', code: sent ? 'Check your email' : 'Enter your code', invited: `Welcome, ${person?.name}`, create: `Welcome, ${person?.name}` }[step]
  const tint = step === 'invited' ? TEAMS[person!.invitations[0].team_id].c : step === 'login' ? '#f6f3ec' : TEAMS[team].c

  return (
    <dialog ref={dialog} id="account" aria-labelledby="account-title" onClose={onClose} className={step} style={vars({ '--c': tint })}
      onMouseDown={event => { if (event.target === dialog.current && (step === 'login' || step === 'join')) dialog.current?.close() }}>
      <form onSubmit={submit} key={step}>
        <i className="lamp" aria-hidden="true" />
        <button type="button" className="shut" aria-label="Close" onClick={() => dialog.current?.close()}>✕</button>
        <h2 id="account-title">{title}</h2>

        {step === 'code' && <>
          {sent ? <p className="mut">We sent a 6-digit code to <b>{form?.email}</b>. It works for 10 minutes. Look in spam too.</p>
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
              <button type="button" className="btn go" disabled={busy} onClick={() => attempt(async () => onIn(await join(i.id)))}>{busy ? 'One moment…' : `Join the ${TEAMS[i.team_id].name} team`}</button>
            </section>))}
          <button type="button" className="btn" disabled={busy} onClick={() => go('create')}>No, create my own organization</button>
        </>}
        {step === 'create' && <>
          <p className="mut">Create your organization. You become its admin and invite the others.</p>
          <div><label htmlFor="organization">Organization name</label><input className="f" id="organization" name="organization" autoComplete="organization" required minLength={2} maxLength={60} /></div>
        </>}

        {(step === 'login' || step === 'join') && <>
          {ways.google && <a className="btn google" href={ways.google}><GoogleMark />Continue with Google</a>}
          {ways.google && byEmail && <p className="or"><span>or with email</span></p>}
        </>}
        <div className="pair">
        {step === 'join' && byEmail && <div><label htmlFor="name">Name</label><input className="f" id="name" name="name" autoComplete="name" required minLength={2} maxLength={60} /></div>}
        {(step === 'login' || step === 'join') && byEmail &&
          <div><label htmlFor="email">Email</label><input className="f" id="email" name="email" type="email" autoComplete="email" required maxLength={254} /></div>}
        </div>
        {(step === 'login' || step === 'join') && byEmail && password}
        {step === 'create' && teams}

        {problem && <p role="alert">{problem}</p>}
        {((byEmail && (step === 'login' || step === 'join')) || step === 'create') &&
          <button className="btn go" disabled={busy}>{busy ? 'One moment…' : step === 'login' ? 'Log in' : step === 'join' ? 'Send me a code' : 'Create organization'}</button>}
        {step === 'code' && <div className="row ends">
          <button type="button" className="link" disabled={busy || wait > 0} onClick={() => form && sendCode(form)}>{wait > 0 ? `New code in ${wait}s` : 'Send a new code'}</button>
          <button type="button" className="link" onClick={() => go('join')}>Change details</button>
        </div>}
        {step === 'login' && (ways.email || ways.google) && <p className="swap">New here? <button type="button" className="link" onClick={() => go('join')}>Create an account</button></p>}
        {step === 'join' && <p className="swap">Already have an account? <button type="button" className="link" onClick={() => go('login')}>Log in</button></p>}
        {step === 'create' && (person!.invitations.length
          ? <button type="button" className="link" onClick={() => go('invited')}>Back to the invitation</button>
          : <p className="mut sm">{person!.can_be_invited ? <>Waiting for a colleague’s invitation? Ask your admin to invite <b>{person!.email}</b>, then log in again.</>
            : 'Joining a colleague’s organization works only with a Gmail or Google Workspace address.'}</p>)}
        {step === 'invited' && <p className="mut sm">One email address belongs to one organization and one team. Only an admin can change your team later.</p>}
        {step !== 'login' && step !== 'code' && <p className="mut sm">The people in your organization can see your name and email address. <a href="/privacy.html" target="_blank">Privacy</a></p>}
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
