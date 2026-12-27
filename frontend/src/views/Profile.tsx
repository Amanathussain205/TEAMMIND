import { get, post, remove } from '../api'
import { useAction, useLoad, useRoom } from '../context'
import { TEAMS } from '../teams'
import { TeamPage } from './TeamPage'
import type { People, Preference, TeamProfile } from '../types'

export function Profile() {
  const { user, personal } = useRoom()
  const { busy, run } = useAction()
  const { data, error } = useLoad(() => get<{ profile: TeamProfile | null }>('/profile'))
  const { data: preferences, set } = useLoad(() => get<Preference[]>('/preferences'))
  return (
    <>
      <h1>How you like your answers</h1>
      <p className="lead">Tell TeamMind once and it writes every answer to you that way. Only you see this list, and you can delete it any time.</p>
      <form className="pane new wish" onSubmit={event => {
        event.preventDefault()
        const form = event.currentTarget
        run(async () => { set(await post<Preference[]>('/preferences', { text: String(new FormData(form).get('text')) })); form.reset() })
      }}>
        <div><label htmlFor="wish">Remember this about me</label><input className="f" id="wish" name="text" minLength={3} maxLength={200} required autoComplete="off" placeholder="Use short bullet points" /></div>
        <button className="btn go" disabled={busy}>Remember</button>
      </form>
      {!!preferences?.length && <ul className="pane docs">{preferences.map(p => (
        <li key={p.id}><div dir="auto">{p.text}</div><button className="link" disabled={busy} onClick={() => run(async () => { await remove(`/preferences/${p.id}`); set(preferences.filter(x => x.id !== p.id)) })}>Delete</button></li>))}</ul>}
      {!personal && <><h1 className="second">How the {TEAMS[user.team_id].name} team writes</h1>
      <p className="lead">Learned from your own documents and approved by a person. It holds style, never facts.</p>
      {error && <p className="problem" role="alert">{error}</p>}
      {data && !data.profile && <p className="lead">This team has no approved profile yet.</p>}
      {data?.profile && <div className="prof">
        <section><h2>Tone</h2><ul>{data.profile.tone.map(p => <li key={p.text}>{p.text}<p className="mut">{p.document}</p></li>)}</ul></section>
        <section><h2>Words this team uses</h2><ul>{data.profile.key_terms.map(t => <li key={t.term}><b>{t.term}</b><p>{t.meaning}</p></li>)}</ul></section>
      </div>}</>}
      {personal && <TeamPage />}
      {personal && <Leaving />}
    </>
  )
}

/** Deleting the account, and for an admin also the whole organization. */
function Leaving() {
  const { user, confirm, leave } = useRoom()
  const { busy, run } = useAction()
  const { data } = useLoad(() => get<People>('/people'))
  if (!data) return null
  const alone = data.people.length === 1
  const stuck = !alone && user.is_admin && data.people.filter(p => p.is_admin).length === 1
  const ask = (title: string, text: string, action: string, path: string, done: string) => confirm({
    title, text: `${text} Nobody can bring them back.`, action, type: 'delete', onYes: () => { run(async () => { await remove(path); leave(done) }) },
  })
  return (
    <section className="account">
      <h2>Your account</h2>
      <p className="mut">{alone ? `You are the only person in ${data.organization}, so deleting your account also deletes the organization and all its documents.`
        : stuck ? 'You are the only admin. Make someone else admin on the People page before you delete your account.'
        : 'Your chats and settings are deleted too. Documents you added stay with your team.'}</p>
      <div className="row">
        {!stuck && <button className="btn" disabled={busy} onClick={() => ask('Delete your account?', alone
          ? 'Your documents, chats, gaps and settings in all three teams are deleted for good.' : 'Your login, chats and settings are deleted for good. Documents you added stay with your team.',
        'Delete my account', '/auth/account', 'Your account was deleted.')}>Delete my account</button>}
        {!alone && user.is_admin && <button className="btn" disabled={busy} onClick={() => ask(`Delete ${data.organization}?`,
          `The accounts of all ${data.people.length} people are deleted for good, with every document and chat.`,
          'Delete the organization', '/auth/organization', 'The organization and everything in it were deleted.')}>Delete the organization</button>}
      </div>
    </section>
  )
}
