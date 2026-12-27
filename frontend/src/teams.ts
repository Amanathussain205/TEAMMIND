import type { CSSProperties } from 'react'
import type { TeamId } from './types'

export const TEAMS: Record<TeamId, { name: string; c: string; bg: string; deep: string }> = {
  dev: { name: 'Development', c: '#8db2ff', bg: '#122757', deep: '#0a1530' },
  sales: { name: 'Sales', c: '#ffb878', bg: '#4b2a12', deep: '#241207' },
  social: { name: 'Social Media', c: '#ff9cc6', bg: '#4d1838', deep: '#260a1b' },
}
export const TEAM_IDS = Object.keys(TEAMS) as TeamId[]
export const others = (team: TeamId) => TEAM_IDS.filter(id => id !== team)

/** Lets TypeScript accept CSS variables such as --c in a style. */
export const vars = (values: Record<`--${string}`, string>) => values as CSSProperties

export const niceTime = (iso: string) =>
  new Date(iso).toLocaleString('en-GB', { day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' })

export const niceDate = (iso: string) =>
  new Date(`${iso}T00:00:00`).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' })
