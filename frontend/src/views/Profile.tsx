import { get, post, remove } from '../api'
import { useAction, useLoad, useRoom } from '../context'
import { TEAMS } from '../teams'
import type { Preference, TeamProfile } from '../types'

export function Profile() {
  const { user, personal, confirm, leave } = useRoom()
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
      {personal && <section className="account">
        <h2>Your account</h2>
        <p className="mut">Deleting it also deletes your documents, chats and settings in every team.</p>
        <button className="btn" disabled={busy} onClick={() => confirm({
          title: 'Delete your account?', text: 'Your documents, chats, gaps and settings in all three teams are deleted for good. Nobody can bring them back.',
          action: 'Delete my account', type: 'delete',
          onYes: () => { run(async () => { await remove('/auth/account'); leave('Your account and everything in it were deleted.') }) },
        })}>Delete my account</button>
      </section>}
    </>
  )
}
