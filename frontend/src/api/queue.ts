// What students and TAs can do to a queue. Each call changes the queue on the server;
// every open page then gets the new state over its live connection.

import { api } from './client'
import type { Entry, OfficeHoursSession, Place, Spot } from './types'

export type { Place } from './types'

export const PLACE_LABELS: Record<Place, string> = {
  in_person: 'In the room',
  zoom: 'On Zoom',
}

export const TOPIC_MAX_LENGTH = 200

export interface JoinRequest {
  topic: string
  place: Place
}

export function joinQueue(sessionId: number, request: JoinRequest): Promise<Spot> {
  return api('POST', `/sessions/${sessionId}/entries`, request)
}

export function leaveQueue(sessionId: number): Promise<void> {
  return api('DELETE', `/sessions/${sessionId}/entries/me`)
}

export function openSession(courseId: number): Promise<OfficeHoursSession> {
  return api('POST', `/courses/${courseId}/sessions`)
}

export function closeSession(sessionId: number): Promise<OfficeHoursSession> {
  return api('POST', `/sessions/${sessionId}/close`)
}

export function callNext(sessionId: number): Promise<Entry> {
  return api('POST', `/sessions/${sessionId}/call-next`)
}

export function finishEntry(entryId: number, status: 'helped' | 'no_show'): Promise<Entry> {
  return api('PATCH', `/entries/${entryId}`, { status })
}
