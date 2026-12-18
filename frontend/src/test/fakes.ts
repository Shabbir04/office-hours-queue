// Stand-ins for the server in tests: a fake fetch that answers listed routes,
// a fake WebSocket the test drives, and builders for the API's shapes.

import { act } from '@testing-library/react'
import { vi } from 'vitest'
import type { Course, CourseState, Entry, Me, OfficeHoursSession, Spot } from '../api/types'

// ---------- fetch ----------

interface Answer {
  status?: number
  body?: unknown
}
type Route = Answer | ((body: unknown) => Answer)

export interface ApiCall {
  method: string
  path: string
  body: unknown
}

/** Requests no route answered. setup.ts fails the test if any are left. */
export const unexpectedRequests: string[] = []

/**
 * Answers requests by "METHOD /path" (the path without /api/v1).
 * A route can be a fixed answer or a function of the request body.
 */
export function mockApi(routes: Record<string, Route>): ApiCall[] {
  const calls: ApiCall[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), window.location.href)
      const method = init?.method ?? 'GET'
      const path = url.pathname.replace(/^\/api\/v1/, '')
      const body = init?.body ? JSON.parse(String(init.body)) : undefined
      calls.push({ method, path, body })
      const route = routes[`${method} ${path}`]
      if (route === undefined) {
        unexpectedRequests.push(`${method} ${path}`)
        return new Response(JSON.stringify({ detail: 'No route in this test.' }), { status: 404 })
      }
      const answer = typeof route === 'function' ? route(body) : route
      const status = answer.status ?? 200
      return new Response(status === 204 ? null : JSON.stringify(answer.body ?? null), {
        status,
        headers: { 'Content-Type': 'application/json' },
      })
    }),
  )
  return calls
}

// ---------- WebSocket ----------

export class FakeWebSocket {
  static instances: FakeWebSocket[] = []

  static get last(): FakeWebSocket {
    const socket = FakeWebSocket.instances.at(-1)
    if (!socket) throw new Error('The page opened no WebSocket.')
    return socket
  }

  readonly url: string
  onopen: ((event: Event) => void) | null = null
  onmessage: ((event: MessageEvent<string>) => void) | null = null
  onclose: ((event: CloseEvent) => void) | null = null
  closedByPage = false

  constructor(url: string | URL) {
    this.url = String(url)
    FakeWebSocket.instances.push(this)
  }

  close(): void {
    this.closedByPage = true
  }

  /** The server sends the course state. */
  sendState(state: CourseState): void {
    this.deliver({ type: 'state', state })
  }

  sendPing(): void {
    this.deliver({ type: 'ping' })
  }

  /** The server (or the network) closes the connection. */
  serverClose(code = 1006): void {
    act(() => this.onclose?.({ code } as CloseEvent))
  }

  private deliver(message: unknown): void {
    act(() => this.onmessage?.({ data: JSON.stringify(message) } as MessageEvent<string>))
  }
}

export function installFakeWebSocket(): void {
  FakeWebSocket.instances = []
  vi.stubGlobal('WebSocket', FakeWebSocket)
}

// ---------- The API's shapes ----------

const MINUTE = 60_000
export const minutesAgo = (minutes: number) => new Date(Date.now() - minutes * MINUTE).toISOString()

export function makeMe(overrides: Partial<Me> = {}): Me {
  return { id: 3, email: 'ana@luc.edu', name: 'Ana Reyes', courses: [], ...overrides }
}

export function makeCourse(overrides: Partial<Course> = {}): Course {
  return {
    id: 1,
    code: 'COMP 330',
    title: 'Software Engineering',
    term: 'Spring 2027',
    role: 'student',
    join_code: null,
    ...overrides,
  }
}

export function makeSession(overrides: Partial<OfficeHoursSession> = {}): OfficeHoursSession {
  return { id: 7, course_id: 1, opened_at: minutesAgo(30), closed_at: null, ...overrides }
}

export function makeSpot(overrides: Partial<Spot> = {}): Spot {
  return {
    entry_id: 11,
    session_id: 7,
    status: 'waiting',
    position: 2,
    ahead: 1,
    topic: 'Lab 4, question 2',
    place: 'zoom',
    joined_at: minutesAgo(5),
    called_at: null,
    ...overrides,
  }
}

export function makeEntry(overrides: Partial<Entry> = {}): Entry {
  return {
    id: 11,
    student_id: 3,
    student_name: 'Ana Reyes',
    student_email: 'ana@luc.edu',
    topic: 'Lab 4, question 2',
    place: 'zoom',
    status: 'waiting',
    position: 1,
    joined_at: minutesAgo(5),
    called_at: null,
    called_by: null,
    ...overrides,
  }
}

export function makeState(overrides: Partial<CourseState> = {}): CourseState {
  return {
    course: makeCourse(),
    session: makeSession(),
    waiting_count: 0,
    queue: null,
    spot: null,
    ...overrides,
  }
}
