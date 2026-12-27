import { TEAMS, vars } from './teams'
import type { TeamId } from './types'

/** A team's name in its own color. */
export const TeamTag = ({ team }: { team: TeamId }) => <span className="team-tag" style={vars({ '--t': TEAMS[team].c })}>{TEAMS[team].name}</span>
