import { act, renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { FakeWebSocket, makeState, mockApi, installFakeWebSocket } from '../test/fakes'
import { HEARTBEAT_TIMEOUT_MS, RETRY_DELAYS_MS, useCourseState } from './live'

beforeEach(() => {
  vi.useFakeTimers()
  vi.spyOn(Math, 'random').mockReturnValue(0) // no jitter, so the waits are exact
  installFakeWebSocket()
})

function wait(ms: number) {
  act(() => vi.advanceTimersByTime(ms))
}

describe('the live connection', () => {
  it('connects to the course and takes each state it is sent', () => {
    const { result } = renderHook(() => useCourseState(1))
    expect(result.current.connection).toBe('connecting')
    expect(FakeWebSocket.last.url).toBe('ws://localhost:3000/api/v1/courses/1/live')

    FakeWebSocket.last.sendState(makeState({ waiting_count: 3 }))

    expect(result.current.connection).toBe('live')
    expect(result.current.state?.waiting_count).toBe(3)
  })

  it('reconnects after a drop, waiting longer each time it fails', () => {
    const { result } = renderHook(() => useCourseState(1))
    FakeWebSocket.last.sendState(makeState())

    FakeWebSocket.last.serverClose(1006)
    expect(result.current.connection).toBe('reconnecting')
    expect(result.current.state).not.toBeNull() // the last state stays on screen

    for (const [tries, delay] of RETRY_DELAYS_MS.slice(0, 3).entries()) {
      wait(delay - 1)
      expect(FakeWebSocket.instances).toHaveLength(tries + 1)
      wait(1)
      expect(FakeWebSocket.instances).toHaveLength(tries + 2)
      FakeWebSocket.last.serverClose(1006) // this try fails too
    }
  })

  it('reloads the whole state on reconnecting, and starts the waits over', () => {
    const { result } = renderHook(() => useCourseState(1))
    FakeWebSocket.last.sendState(makeState({ waiting_count: 1 }))
    FakeWebSocket.last.serverClose(1006)
    wait(RETRY_DELAYS_MS[0])

    FakeWebSocket.last.sendState(makeState({ waiting_count: 4 }))
    expect(result.current.connection).toBe('live')
    expect(result.current.state?.waiting_count).toBe(4)

    FakeWebSocket.last.serverClose(1001)
    wait(RETRY_DELAYS_MS[0])
    expect(FakeWebSocket.instances).toHaveLength(3)
  })

  it('gives up on a connection that goes silent, and opens a new one', () => {
    renderHook(() => useCourseState(1))
    const first = FakeWebSocket.last
    first.sendState(makeState())

    wait(HEARTBEAT_TIMEOUT_MS - 1_000)
    first.sendPing() // pings keep it alive
    wait(HEARTBEAT_TIMEOUT_MS - 1_000)
    expect(first.closedByPage).toBe(false)

    wait(1_000)
    expect(first.closedByPage).toBe(true)
    wait(RETRY_DELAYS_MS[0])
    expect(FakeWebSocket.instances).toHaveLength(2)
  })

  it('tries at once when the device comes back online', () => {
    renderHook(() => useCourseState(1))
    FakeWebSocket.last.serverClose(1006)
    expect(FakeWebSocket.instances).toHaveLength(1)

    act(() => {
      window.dispatchEvent(new Event('online'))
    })

    expect(FakeWebSocket.instances).toHaveLength(2)
  })

  it('stops for good when not in the course', () => {
    const { result } = renderHook(() => useCourseState(1))

    FakeWebSocket.last.serverClose(4404)
    wait(60_000)

    expect(result.current.notInCourse).toBe(true)
    expect(FakeWebSocket.instances).toHaveLength(1)
  })

  it('stops for good and says so when signed out', () => {
    const signedOut = vi.fn()
    window.addEventListener('ohq:signed-out', signedOut)
    renderHook(() => useCourseState(1))

    FakeWebSocket.last.serverClose(4401)
    wait(60_000)

    expect(signedOut).toHaveBeenCalledTimes(1)
    expect(FakeWebSocket.instances).toHaveLength(1)
    window.removeEventListener('ohq:signed-out', signedOut)
  })

  it('hangs up when the page closes', () => {
    const { unmount } = renderHook(() => useCourseState(1))
    const socket = FakeWebSocket.last

    unmount()
    wait(60_000)

    expect(socket.closedByPage).toBe(true)
    expect(FakeWebSocket.instances).toHaveLength(1)
  })

  it('never lets an older HTTP answer replace a newer live one', async () => {
    vi.useRealTimers()
    let answer: (value: Response) => void = () => {}
    vi.stubGlobal('fetch', () => new Promise<Response>((resolve) => (answer = resolve)))
    const { result } = renderHook(() => useCourseState(1))

    const refreshing = result.current.refresh()
    FakeWebSocket.last.sendState(makeState({ waiting_count: 5 })) // arrives first
    answer(new Response(JSON.stringify(makeState({ waiting_count: 2 })), { status: 200 }))
    await act(() => refreshing)

    expect(result.current.state?.waiting_count).toBe(5)
  })

  it('takes the HTTP answer when nothing newer came live', async () => {
    vi.useRealTimers()
    mockApi({ 'GET /courses/1/state': { body: makeState({ waiting_count: 2 }) } })
    const { result } = renderHook(() => useCourseState(1))

    await act(() => result.current.refresh())

    expect(result.current.state?.waiting_count).toBe(2)
  })
})
