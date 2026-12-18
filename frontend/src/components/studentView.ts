import type { CourseState } from '../api/types'

export type StudentView = 'closed' | 'join' | 'waiting' | 'called'

export function studentView(state: CourseState): StudentView {
  const open = state.session !== null && state.session.closed_at === null
  if (state.spot?.status === 'called') return 'called'
  if (state.spot) return 'waiting'
  return open ? 'join' : 'closed'
}
