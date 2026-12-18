// Keeps a course page up to date over a WebSocket, and reconnects when it drops.
//
// The server sends the whole course state when the connection opens and after every
// change, so reconnecting is also reloading: the first message brings the page up to
// date. With nothing changing, it sends a ping every 25 seconds; silence for longer
// than HEARTBEAT_TIMEOUT_MS means the connection is dead even if the browser hasn't
// noticed (common on phones and laptops waking from sleep).

import { useCallback, useEffect, useRef, useState } from 'react'
import { API_PREFIX, api, SIGNED_OUT_EVENT } from './client'
import type { CourseState } from './types'

export type Connection = 'connecting' | 'live' | 'reconnecting'

export const HEARTBEAT_TIMEOUT_MS = 60_000
/** Waits between tries, then the last one again. Each gets up to 30% more, at random,
 * so 200 students don't all reconnect in the same instant after a deploy. */
export const RETRY_DELAYS_MS = [1_000, 2_000, 5_000, 10_000, 15_000]

// Close codes the server uses (see backend/app/api/live.py).
const CLOSE_SIGNED_OUT = 4401
const CLOSE_NOT_IN_COURSE = 4404

export interface LiveCourse {
  state: CourseState | null
  connection: Connection
  /** The person isn't in this course (or was just removed from it). */
  notInCourse: boolean
  /** Read the state over HTTP now, without waiting for the live connection. */
  refresh: () => Promise<void>
}

function liveUrl(courseId: number): string {
  const url = new URL(`${API_PREFIX}/courses/${courseId}/live`, window.location.href)
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
  return url.toString()
}

/** Pages using this are keyed by course id (see App), so each course starts fresh. */
export function useCourseState(courseId: number): LiveCourse {
  const [state, setState] = useState<CourseState | null>(null)
  const [connection, setConnection] = useState<Connection>('connecting')
  const [notInCourse, setNotInCourse] = useState(false)
  // Counts live updates, so an HTTP answer that left before the latest one can't undo it.
  const updates = useRef(0)

  useEffect(() => {
    let socket: WebSocket | null = null
    let retryTimer: ReturnType<typeof setTimeout> | undefined
    let watchdog: ReturnType<typeof setTimeout> | undefined
    let failures = 0
    let lastHeard = Date.now()
    let stopped = false

    function hangUp() {
      clearTimeout(watchdog)
      if (socket) {
        socket.onopen = socket.onmessage = socket.onclose = null
        socket.close()
        socket = null
      }
    }

    function heard() {
      lastHeard = Date.now()
      clearTimeout(watchdog)
      watchdog = setTimeout(retry, HEARTBEAT_TIMEOUT_MS)
    }

    function retry() {
      hangUp()
      if (stopped) return
      setConnection('reconnecting')
      const base = RETRY_DELAYS_MS[Math.min(failures, RETRY_DELAYS_MS.length - 1)]
      failures += 1
      clearTimeout(retryTimer)
      retryTimer = setTimeout(connect, base * (1 + Math.random() * 0.3))
    }

    function connect() {
      clearTimeout(retryTimer)
      hangUp()
      socket = new WebSocket(liveUrl(courseId))
      heard() // also gives up on a connection that never opens
      socket.onmessage = (event: MessageEvent<string>) => {
        heard()
        const message = JSON.parse(event.data) as { type: string; state?: CourseState }
        if (message.type === 'state' && message.state) {
          failures = 0
          updates.current += 1
          setState(message.state)
          setConnection('live')
        }
      }
      socket.onclose = (event: CloseEvent) => {
        if (event.code === CLOSE_SIGNED_OUT) {
          stop()
          window.dispatchEvent(new Event(SIGNED_OUT_EVENT))
        } else if (event.code === CLOSE_NOT_IN_COURSE) {
          stop()
          setNotInCourse(true)
        } else {
          retry()
        }
      }
    }

    function stop() {
      stopped = true
      clearTimeout(retryTimer)
      hangUp()
    }

    // Back online, or back to this tab after a while: try now instead of waiting.
    function tryNow() {
      if (stopped) return
      const silent = Date.now() - lastHeard > HEARTBEAT_TIMEOUT_MS
      if (socket === null || silent) {
        failures = 0
        connect()
      }
    }
    function onVisible() {
      if (document.visibilityState === 'visible') tryNow()
    }

    connect()
    window.addEventListener('online', tryNow)
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      stop()
      window.removeEventListener('online', tryNow)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [courseId])

  const refresh = useCallback(async () => {
    const before = updates.current
    const fresh = await api<CourseState>('GET', `/courses/${courseId}/state`)
    if (updates.current === before) setState(fresh)
  }, [courseId])

  return { state, connection, notInCourse, refresh }
}
