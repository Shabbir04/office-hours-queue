// Talks to the queue. For now it returns fake data, so the screens can be
// built before the real API exists. Later steps swap these two functions for
// calls to the FastAPI back end, and the screens don't need to change.

export type Place = 'in_person' | 'zoom'

export const PLACE_LABELS: Record<Place, string> = {
  in_person: 'In the room',
  zoom: 'On Zoom',
}

export const TOPIC_MAX_LENGTH = 200

export interface JoinRequest {
  topic: string
  place: Place
}

export interface QueueSpot {
  entryId: string
  topic: string
  place: Place
  /** 1 means this student is called next. */
  position: number
  /** How many students are ahead of this one. */
  ahead: number
}

const FAKE_PEOPLE_AHEAD = 2
// Pretend the network takes a moment, except in tests.
const FAKE_DELAY_MS = import.meta.env.MODE === 'test' ? 0 : 400

function wait(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

export async function joinQueue(request: JoinRequest): Promise<QueueSpot> {
  await wait(FAKE_DELAY_MS)
  return {
    entryId: crypto.randomUUID(),
    topic: request.topic,
    place: request.place,
    position: FAKE_PEOPLE_AHEAD + 1,
    ahead: FAKE_PEOPLE_AHEAD,
  }
}

export async function leaveQueue(_entryId: string): Promise<void> {
  await wait(FAKE_DELAY_MS)
}
