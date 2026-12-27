import { useState } from 'react'
import { get, post, put, takeBack } from '../api'
import { ANALYSIS_COST, useAction, useLoad, useRoom } from '../context'
import { Loading } from '../Loading'
import { niceTime, TEAMS } from '../teams'
import type { LivePoint, LiveProfile, ProfileContent } from '../types'

const NOTHING = { text: '', term: '', meaning: '', document: '', quote: '' }

/** The team's profile in an organization: everyone reads it, the team lead writes and approves it. */
export function TeamPage() {
  const { user, toast, confirm } = useRoom()
  const { busy, run } = useAction()
  const { data, set, error } = useLoad(() => get<LiveProfile>('/team-profile'))
  const [building, setBuilding] = useState(false)
  if (!data) return error ? <p className="problem" role="alert">{error}</p> : <Loading />
  const { approved, draft, sections } = data
  const lead = user.role === 'lead'
  const team = TEAMS[user.team_id].name

  const build = () => run(async () => {
    setBuilding(true)
    try {
      const next = await post<LiveProfile & { removed: number }>('/team-profile/draft')
      set(next)
      toast(next.removed ? `The draft is ready. ${next.removed} ${next.removed === 1 ? 'point' : 'points'} without a real quote left out` : 'The draft is ready. Please check it')
    } finally { setBuilding(false) }
  })
  const act = (action: () => Promise<LiveProfile>, done: string) => run(async () => { set(await action()); toast(done) })

  return (
    <section>
      <h1 className="second">How the {team} team works</h1>
      <p className="lead">Goals, roles, rules and writing style, taken from your own documents. The team lead checks and approves every version.</p>
      <p className="note mut">{data.in_answers ? 'The writing style of the approved profile shapes how answers are written. Facts still come only from your documents.'
        : 'Answers do not use the profile yet, because it has not passed our quality test. Voice questions already use it to spell your team’s words correctly.'}</p>

      {draft && <Editor key={draft.version} draft={draft} sections={sections} busy={busy}
        onSave={content => act(() => put<LiveProfile>('/team-profile/draft', content), 'The draft is saved')}
        onApprove={content => act(() => post<LiveProfile>('/team-profile/approve', content), `Version ${draft.version} is now your team’s profile`)}
        onDiscard={() => confirm({ title: 'Delete this draft?', text: 'Your corrections in it are lost. The approved profile stays.', action: 'Delete',
          onYes: () => { act(() => takeBack<LiveProfile>('/team-profile/draft'), 'The draft was deleted') } })} />}

      {!draft && lead && <div className="row note"><button className="btn go" disabled={busy} onClick={build}>{approved ? 'Draft a new version' : 'Draft our team profile'}</button>
        <span className="mut sm">{approved ? 'Your approved points stay. The AI adds what is missing.' : 'The AI reads your team’s documents, without confidential parts.'} Counts as {ANALYSIS_COST} questions.</span></div>}
      {building && <div className="waiting" role="status">Reading your documents. This can take a minute<div className="think" /></div>}
      {!approved && !lead && <p className="lead">Your team has no approved profile yet. Your team lead can make one here.</p>}

      {approved && <>
        <p className="note">Version {approved.version}, approved by {approved.approved_by} on {niceTime(approved.at)}</p>
        <div className="prof">{Object.entries(sections).filter(([id]) => approved.content[id]?.length).map(([id, title]) => (
          <section key={id}><h2>{title}</h2><ul>{approved.content[id].map((p, i) => (
            <li key={i} dir="auto">{p.term ? <><b>{p.term}</b><p>{p.meaning}</p></> : p.text}<Source point={p} /></li>))}</ul></section>))}</div>
      </>}

      {data.versions.length > 1 && <section className="history"><h2>Earlier versions</h2><ol>{data.versions.filter(v => v.status === 'replaced').map(v => (
        <li key={v.version}><time dateTime={v.at}>{niceTime(v.at)}</time><p>Version {v.version}, approved by {v.approved_by}</p>
          {lead && !draft && <button className="link" disabled={busy} onClick={() => act(() => post<LiveProfile>(`/team-profile/versions/${v.version}/draft`), 'Check the draft, then approve it')}>Use as a new draft</button>}
        </li>))}</ol></section>}
    </section>
  )
}

const Source = ({ point }: { point: LivePoint }) =>
  <p className="mut">{point.quote ? <>{point.document}: “{point.quote}”</> : 'Without a quote from your documents'}</p>

/** The lead corrects the draft here. Nothing counts until it is approved. */
function Editor({ draft, sections, busy, onSave, onApprove, onDiscard }: {
  draft: ProfileContent; sections: Record<string, string>; busy: boolean
  onSave: (content: ProfileContent['content']) => void; onApprove: (content: ProfileContent['content']) => void; onDiscard: () => void
}) {
  const [content, setContent] = useState(draft.content)
  const edit = (id: string, points: LivePoint[]) => setContent({ ...content, [id]: points })
  const change = (id: string, index: number, part: Partial<LivePoint>) => edit(id, content[id].map((p, i) => (i === index ? { ...p, ...part } : p)))
  return (
    <form className="pane draft" onSubmit={event => { event.preventDefault(); onApprove(content) }}>
      <h2>Draft of version {draft.version}</h2>
      <p className="mut">Only you see this. Correct it, remove what is wrong, add what is missing, then approve it for your team.</p>
      {Object.entries(sections).map(([id, title]) => (
        <fieldset key={id}><legend>{title}</legend>
          {content[id].map((p, i) => (
            <div className="point" key={i}>
              {id === 'key_terms' ? <div className="term">
                <input className="f" aria-label={`Word ${i + 1}`} value={p.term} required maxLength={400} dir="auto" onChange={event => change(id, i, { term: event.target.value })} />
                <input className="f" aria-label={`Meaning of word ${i + 1}`} value={p.meaning} required maxLength={400} dir="auto" onChange={event => change(id, i, { meaning: event.target.value })} />
              </div> : <textarea className="f" aria-label={`${title}, point ${i + 1}`} rows={2} value={p.text} required maxLength={400} dir="auto" onChange={event => change(id, i, { text: event.target.value })} />}
              <button type="button" className="link" aria-label={`Remove point ${i + 1} of ${title}`} onClick={() => edit(id, content[id].filter((_, n) => n !== i))}>Remove</button>
              <Source point={p} />
            </div>))}
          {content[id].length < 15 && <button type="button" className="link" onClick={() => edit(id, [...content[id], NOTHING])}>Add to {title.toLowerCase()}</button>}
        </fieldset>))}
      <div className="row">
        <button className="btn go" disabled={busy}>Approve for the team</button>
        <button type="button" className="btn" disabled={busy} onClick={event => { if (event.currentTarget.form!.reportValidity()) onSave(content) }}>Save for later</button>
        <button type="button" className="btn" disabled={busy} onClick={onDiscard}>Delete the draft</button>
      </div>
    </form>
  )
}
