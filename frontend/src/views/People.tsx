import { useState } from 'react'
import { change, changePerson, get, post, remove } from '../api'
import { useAction, useLoad, useRoom } from '../context'
import { Box } from '../Dialogs'
import { Loading } from '../Loading'
import { niceDate, niceTime, TEAM_IDS, TEAMS } from '../teams'
import { TeamTag } from '../TeamTag'
import type { Change, People as Everyone, Person, Role, TeamId } from '../types'

const ROLES: Record<Role, string> = { member: 'Member', lead: 'Team lead' }

/** Who is in which team. Only an admin gets the buttons, and the server checks the same rules again. */
export function People() {
  const room = useRoom()
  const { user } = room
  const { busy, run } = useAction()
  const { data, set, error, reload } = useLoad(() => get<Everyone>('/people'))
  const [changing, setChanging] = useState<Person | null>(null)
  const [naming, setNaming] = useState(false)
  if (!data) return error ? <p className="problem" role="alert">{error}</p> : <><h1>People</h1><Loading /></>
  const admins = data.people.filter(p => p.is_admin).map(p => p.name)
  const missing = TEAM_IDS.filter(id => data.people.some(p => p.team_id === id) && !data.people.some(p => p.team_id === id && p.role === 'lead'))

  const save = (person: Person, place: { team_id: TeamId; role: Role; is_admin: boolean }) => run(async () => {
    const me = await changePerson(person.user_id, place)
    if (me) room.become(me)
    await reload()
    room.toast(place.team_id === person.team_id ? `${person.name} was updated` : `${person.name} is now in ${TEAMS[place.team_id].name}`)
  })
  return (
    <>
      <h1>People at {data.organization}</h1>
      <p className="lead">{user.is_admin ? 'You are an admin. You decide who is in which team. You still see only your own team’s documents.'
        : `You are in the ${TEAMS[user.team_id].name} team. Only an admin (${admins.join(', ')}) can change who is in which team.`}</p>
      {user.is_admin && <>
        <button className="link" onClick={() => setNaming(true)}>Rename the organization</button>
        <form className="pane new invite" onSubmit={event => {
          event.preventDefault()
          const form = event.currentTarget
          const { email, team, role } = Object.fromEntries(new FormData(form))
          run(async () => {
            const { emailed, ...everyone } = await post<Everyone & { emailed: boolean }>('/people/invitations', { email, team_id: team, role })
            set(everyone)
            form.reset()
            room.toast(emailed ? 'Invited. An email with a link is on its way' : 'The place is kept, but no email was sent. Please tell them yourself')
          })
        }}>
          <div><label htmlFor="email">Email of the person</label><input className="f" id="email" name="email" type="email" required maxLength={254} autoComplete="off" /></div>
          <div><label htmlFor="team">Team</label><select id="team" name="team">{TEAM_IDS.map(id => <option key={id} value={id}>{TEAMS[id].name}</option>)}</select></div>
          <div><label htmlFor="role">Role</label><RoleSelect id="role" /></div>
          <button className="btn go" disabled={busy}>Invite</button>
        </form>
        <p className="mut sm">We email the person a link to create their account. An invitation works only for an email address that has no TeamMind account yet. For privacy, we can’t tell you whether an address has one.</p>
        {missing.length > 0 && <p className="problem">{missing.map(id => TEAMS[id].name).join(' and ')} {missing.length === 1 ? 'has' : 'have'} no team lead yet.</p>}
      </>}
      <ul className="pane docs people">
        {data.people.map(p => (
          <li key={p.user_id}>
            <div className="who"><b>{p.name}{p.user_id === user.user_id && ' (you)'}</b><p>{p.email}</p></div>
            {p.is_admin && <span className="st">Admin</span>}
            {p.role === 'lead' && <span className="st">Team lead</span>}
            <TeamTag team={p.team_id} />
            {user.is_admin && <button className="btn" disabled={busy} aria-label={`Change ${p.name}`} onClick={() => setChanging(p)}>Change</button>}
          </li>))}
        {data.invitations.map(i => (
          <li key={i.id}>
            <div className="who"><b>{i.email}</b><p>Invited until {niceDate(i.expires_on)}. They join by creating an account with this address.</p></div>
            <span className="st">Waiting</span>
            {i.role === 'lead' && <span className="st">Team lead</span>}
            <TeamTag team={i.team_id} />
            <button className="btn" disabled={busy} aria-label={`Cancel the invitation of ${i.email}`}
              onClick={() => run(async () => { await remove(`/people/invitations/${i.id}`); await reload() })}>Cancel</button>
          </li>))}
      </ul>
      <History key={JSON.stringify(data)} />
      {changing && <ChangePerson person={changing} me={changing.user_id === user.user_id} onSave={place => save(changing, place)} onClose={() => setChanging(null)}
        onRemove={() => room.confirm({
          title: `Remove ${changing.name}?`, text: 'Their login, chats and settings are deleted for good. Documents they added stay with the team.', action: 'Remove',
          onYes: () => { run(async () => { await remove(`/people/${changing.user_id}`); await reload(); room.toast(`${changing.name} was removed`) }) },
        })} />}
      {naming && <Rename now={data.organization} onClose={() => setNaming(false)} onSave={name => run(async () => {
        await change('/people/organization', { name })
        set({ ...data, organization: name })
        room.become({ ...user, organization: name })
      })} />}
    </>
  )
}

/** Who changed what. The server sends a team's own work only to that team. */
function History() {
  const { user } = useRoom()
  const { busy, run } = useAction()
  const { data: changes, set } = useLoad(() => get<Change[]>('/people/history'))
  const [end, setEnd] = useState(false)
  if (!changes) return null
  return (
    <section className="history">
      <h2>Recent changes</h2>
      <p className="mut">Nobody can edit this list. Lines marked {TEAMS[user.team_id].name} are visible only to your team.</p>
      <ol>{changes.map(c => (
        <li key={c.id}><time dateTime={c.at}>{niceTime(c.at)}</time><p dir="auto"><b>{c.who}</b> {c.what}</p>{c.team_only && <TeamTag team={user.team_id} />}</li>))}</ol>
      {!end && changes.length >= 30 && <button className="link" disabled={busy} onClick={() => run(async () => {
        const older = await get<Change[]>(`/people/history?before=${changes.at(-1)!.id}`)
        set([...changes, ...older]); setEnd(older.length < 30)
      })}>Show older changes</button>}
    </section>
  )
}

const RoleSelect = ({ id, value, onChange }: { id: string; value?: Role; onChange?: (role: Role) => void }) => (
  <select id={id} name="role" value={value} onChange={onChange && (event => onChange(event.target.value as Role))}>
    {(Object.keys(ROLES) as Role[]).map(role => <option key={role} value={role}>{ROLES[role]}</option>)}
  </select>
)

function ChangePerson({ person, me, onSave, onRemove, onClose }: {
  person: Person; me: boolean; onSave: (place: { team_id: TeamId; role: Role; is_admin: boolean }) => void; onRemove: () => void; onClose: () => void
}) {
  const [team, setTeam] = useState(person.team_id)
  const [role, setRole] = useState(person.role)
  const [admin, setAdmin] = useState(person.is_admin)
  const moves = team !== person.team_id
  return (
    <Box title={me ? 'Change your place' : `Change ${person.name}`} onSubmit={() => onSave({ team_id: team, role, is_admin: admin })} onClose={onClose}>
      <div><label htmlFor="new-team">Team</label><select id="new-team" value={team} onChange={event => { setTeam(event.target.value as TeamId); setRole('member') }}>
        {TEAM_IDS.map(id => <option key={id} value={id}>{TEAMS[id].name}</option>)}</select></div>
      <div><label htmlFor="new-role">Role in the team</label><RoleSelect id="new-role" value={role} onChange={setRole} /></div>
      <label className="tick"><input type="checkbox" checked={admin} onChange={event => setAdmin(event.target.checked)} />
        <span>Admin<small>Can invite, move and remove people</small></span></label>
      {moves && <p className="mut">{me ? 'You stop' : `${person.name} stops`} seeing {TEAMS[person.team_id].name} documents at once and {me ? 'see' : 'sees'} {TEAMS[team].name}’s instead. Old chats are hidden until a return to {TEAMS[person.team_id].name}.</p>}
      {!me && <button type="button" className="link" onClick={() => { onClose(); onRemove() }}>Remove {person.name} from the organization</button>}
      <div className="row">
        <button type="button" className="btn" onClick={onClose}>Cancel</button>
        <button className="btn go" disabled={!moves && role === person.role && admin === person.is_admin}>{moves ? `Move ${me ? 'me' : person.name}` : 'Save'}</button>
      </div>
    </Box>
  )
}

function Rename({ now, onSave, onClose }: { now: string; onSave: (name: string) => void; onClose: () => void }) {
  const [name, setName] = useState(now)
  return (
    <Box title="Rename the organization" onSubmit={() => onSave(name.trim())} onClose={onClose}>
      <div><label htmlFor="new-name">Name</label><input className="f" id="new-name" value={name} required minLength={2} maxLength={60} autoComplete="off" onChange={event => setName(event.target.value)} /></div>
      <div className="row">
        <button type="button" className="btn" onClick={onClose}>Cancel</button>
        <button className="btn go">Save</button>
      </div>
    </Box>
  )
}
