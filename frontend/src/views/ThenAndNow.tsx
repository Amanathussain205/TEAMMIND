import { useState } from 'react'
import { get, post } from '../api'
import { ANALYSIS_COST, useAction, useLoad, useRoom } from '../context'
import { Loading } from '../Loading'
import { fromProof, Paper } from '../Paper'
import type { Topic } from '../types'

interface Timeline { topics: Topic[] }

export function ThenAndNow() {
  const room = useRoom()
  const { data, set, error } = useLoad(() => get<{ result: Timeline | null }>('/insights/timeline'))
  const { busy, run } = useAction()
  const [topicAt, setTopic] = useState(0)
  const [stopAt, setStop] = useState(99) // 99: the newest point
  const topics = data?.result?.topics
  const topic = topics?.[topicAt]
  const at = topic ? Math.min(stopAt, topic.points.length - 1) : 0
  const point = topic?.points[at]
  return (
    <>
      <h1>See what changed, and when</h1>
      <p className="lead">Old versions never mix into normal answers. Here you can open them on purpose.</p>
      {error && <p className="problem" role="alert">{error}</p>}
      {data && !topics && <div className="row start"><button className="btn go" disabled={busy} onClick={() => run(async () => {
        room.sweep(); set({ result: await post<Timeline>('/insights/timeline') })
      })}>{busy ? 'Reading every document' : 'Find what changed'}</button>{room.personal && <span className="mut sm">Counts as {ANALYSIS_COST} of today’s questions</span>}</div>}
      {!data && !error && <Loading />}
      {topics?.length === 0 && <p className="lead">No changes were found in your documents.</p>}
      {topics && topic && point && <>
        <div className="chips" role="group" aria-label="Topic">
          {topics.map((t, i) => <button key={t.title} aria-pressed={i === topicAt} onClick={() => { setTopic(i); setStop(99) }}>{t.title}</button>)}
        </div>
        <div id="tm">
          <div>
            <p id="val" className={point.value.length > 14 ? 'long' : ''} key={`${topicAt}-${at}`}>{point.value}</p>
            <p className="lead">{topic.note}</p>
            <div className="stops" role="group" aria-label="Point in time">
              {topic.points.map((p, i) => <button key={i} aria-pressed={i === at} onClick={() => setStop(i)}>{p.when}</button>)}
            </div>
          </div>
          <Paper key={`${topicAt}-${at}`} sheet={fromProof(point)} />
        </div>
      </>}
    </>
  )
}
