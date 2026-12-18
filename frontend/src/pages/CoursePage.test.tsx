import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { CourseState } from '../api/types'
import {
  FakeWebSocket,
  makeCourse,
  makeEntry,
  makeSession,
  makeSpot,
  makeState,
  minutesAgo,
  mockApi,
  installFakeWebSocket,
} from '../test/fakes'
import { CoursePage } from './CoursePage'

function openCourse(routes: Parameters<typeof mockApi>[0] = {}) {
  installFakeWebSocket()
  const calls = mockApi(routes)
  render(<CoursePage courseId={1} />)
  return { calls, user: userEvent.setup(), live: FakeWebSocket.last }
}

const closed = makeState({ session: makeSession({ closed_at: minutesAgo(1) }) })
const open = makeState()

describe('the student screen', () => {
  it('waits while office hours are closed, then opens by itself', async () => {
    const { live } = openCourse()
    expect(screen.getByRole('status')).toHaveTextContent('Loading the queue')

    live.sendState(closed)
    expect(screen.getByRole('heading', { name: 'Office hours are closed' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 1 })).toHaveFocus()

    live.sendState({ ...open, waiting_count: 2 })
    expect(screen.getByRole('heading', { name: 'Join the queue' })).toHaveFocus()
    expect(screen.getByText('2 students are waiting.')).toBeInTheDocument()
  })

  it('joins with a topic and place, then shows the spot as the line moves', async () => {
    const withSpot = { ...open, spot: makeSpot(), waiting_count: 2 }
    const { calls, user, live } = openCourse({
      'POST /sessions/7/entries': { status: 201, body: makeSpot() },
      'GET /courses/1/state': { body: withSpot },
    })
    live.sendState(open)

    await user.click(screen.getByRole('radio', { name: 'On Zoom' }))
    await user.type(screen.getByLabelText('What do you need help with?'), '  Lab 4, question 2 ')
    await user.click(screen.getByRole('button', { name: 'Join the queue' }))

    const inLine = await screen.findByRole('heading', { name: "You're in line" })
    await waitFor(() => expect(inLine).toHaveFocus())
    expect(calls.find((call) => call.method === 'POST')?.body).toEqual({
      topic: 'Lab 4, question 2',
      place: 'zoom',
    })
    expect(screen.getByText(/You're number/)).toHaveTextContent("You're number 2 in line")
    expect(screen.getByText('1 person is ahead of you.')).toBeInTheDocument()
    expect(document.title).toBe('#2 in line, COMP 330 · Office Hours Queue')

    // The student ahead is called: the page moves up by itself.
    live.sendState({ ...withSpot, spot: makeSpot({ position: 1, ahead: 0 }) })
    expect(screen.getByText(/You're number/)).toHaveTextContent("You're number 1 in line")
    expect(screen.getByText("You're next. The TA will call you soon.")).toBeInTheDocument()
  })

  it('says loudly when it is your turn, then that it is over', async () => {
    const { live } = openCourse()
    live.sendState({ ...open, spot: makeSpot({ position: 1, ahead: 0 }) })

    live.sendState({ ...open, spot: makeSpot({ status: 'called', position: null, ahead: 0 }) })
    expect(screen.getByRole('heading', { name: "It's your turn" })).toHaveFocus()
    expect(screen.getByRole('alert')).toHaveTextContent('A TA has called you. Watch for them on Zoom.')
    expect(document.title).toBe('Your turn! COMP 330 · Office Hours Queue')

    live.sendState(open)
    // A status message, so screen readers say it without interrupting.
    expect(
      screen.getByText('Your turn is over. If you need more help, join again.'),
    ).toHaveAttribute('role', 'status')
    expect(screen.getByRole('heading', { name: 'Join the queue' })).toHaveFocus()
  })

  it('tells students in the room to walk over', async () => {
    const { live } = openCourse()
    live.sendState({ ...open, spot: makeSpot({ status: 'called', place: 'in_person' }) })

    expect(screen.getByRole('alert')).toHaveTextContent('Head to the TA now.')
  })

  it('leaves the queue', async () => {
    const { calls, user, live } = openCourse({
      'DELETE /sessions/7/entries/me': { status: 204 },
      'GET /courses/1/state': { body: open },
    })
    live.sendState({ ...open, spot: makeSpot() })

    await user.click(screen.getByRole('button', { name: 'Leave the queue' }))

    const joinHeading = await screen.findByRole('heading', { name: 'Join the queue' })
    await waitFor(() => expect(joinHeading).toHaveFocus())
    expect(screen.getByText('You left the queue.')).toBeInTheDocument()
    expect(calls.some((call) => call.method === 'DELETE')).toBe(true)
  })

  it("explains when office hours close before you're called", async () => {
    const { live } = openCourse()
    live.sendState({ ...open, spot: makeSpot() })

    live.sendState(closed)

    expect(screen.getByText('Office hours closed before a TA could call you.')).toBeInTheDocument()
  })

  it('keeps the form and explains when joining fails', async () => {
    const { user, live } = openCourse({
      'POST /sessions/7/entries': { status: 409, body: { detail: 'This session has closed.' } },
    })
    live.sendState(open)

    await user.click(screen.getByRole('radio', { name: 'In the room' }))
    await user.type(screen.getByLabelText('What do you need help with?'), 'Recursion')
    await user.click(screen.getByRole('button', { name: 'Join the queue' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('This session has closed.')
    expect(screen.getByRole('button', { name: 'Join the queue' })).toBeEnabled()
  })

  it('checks both fields before sending, and clears each error once fixed', async () => {
    const { calls, user, live } = openCourse()
    live.sendState(open)

    await user.click(screen.getByRole('button', { name: 'Join the queue' }))
    expect(screen.getByText('Choose where you are: in the room or on Zoom.')).toBeInTheDocument()
    expect(screen.getByText('Tell the TA what you need help with.')).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: 'In the room' })).toHaveFocus()

    await user.click(screen.getByRole('radio', { name: 'On Zoom' }))
    expect(screen.queryByText('Choose where you are: in the room or on Zoom.')).toBeNull()
    await user.type(screen.getByLabelText('What do you need help with?'), '   ')
    expect(screen.getByText('Tell the TA what you need help with.')).toBeInTheDocument()
    expect(calls).toEqual([])
  })

  it('shows its connection and says when it is reconnecting', async () => {
    const { live } = openCourse()
    live.sendState(open)
    expect(screen.getByText('Live: updates by itself')).toBeInTheDocument()

    live.serverClose(1006)

    expect(screen.getByText(/Reconnecting/)).toBeInTheDocument()
    // What was on screen stays, instead of going blank.
    expect(screen.getByRole('heading', { name: 'Join the queue' })).toBeInTheDocument()
  })

  it('says so when you are not in the course', async () => {
    const { live } = openCourse()

    live.serverClose(4404)

    expect(screen.getByRole('heading', { name: 'Course not found' })).toBeInTheDocument()
  })
})

describe('the TA screen', () => {
  const ta = makeCourse({ role: 'ta', join_code: 'ABCD2345' })
  const ana = makeEntry()
  const ben = makeEntry({ id: 12, student_id: 4, student_name: null, student_email: 'ben@luc.edu', topic: 'Recursion', place: 'in_person', position: 2, joined_at: minutesAgo(2) })

  function taState(overrides: Partial<CourseState['queue'] & object> = {}): CourseState {
    return makeState({
      course: ta,
      waiting_count: 2,
      queue: { session_id: 7, open: true, called: [], waiting: [ana, ben], ...overrides },
    })
  }

  it('lists everyone waiting in order, with what they need', async () => {
    const { live } = openCourse()
    live.sendState(taState())

    const waiting = within(screen.getByRole('region', { name: 'Waiting' })).getAllByRole('listitem')
    expect(waiting.map((item) => item.textContent)).toEqual([
      expect.stringContaining('Ana Reyes'),
      expect.stringContaining('ben@luc.edu'),
    ])
    expect(waiting[0]).toHaveTextContent('Lab 4, question 2')
    expect(waiting[0]).toHaveTextContent('On Zoom · waiting 5 min')
    expect(waiting[1]).toHaveTextContent('In the room · waiting 2 min')
    expect(screen.getByText(/2 students are waiting\./)).toBeInTheDocument()
    expect(document.title).toBe('(2) COMP 330 · Office Hours Queue')
    expect(screen.getByRole('link', { name: 'Join link' })).toHaveAttribute('href', '/courses/1/setup')
    expect(screen.queryByRole('link', { name: 'Stats' })).not.toBeInTheDocument()
  })

  it('gives the instructor the setup page and the stats', async () => {
    const { live } = openCourse()
    live.sendState({ ...taState(), course: makeCourse({ role: 'instructor', join_code: 'ABCD2345' }) })

    expect(await screen.findByRole('link', { name: 'Course setup and join link' })).toHaveAttribute(
      'href',
      '/courses/1/setup',
    )
    expect(screen.getByRole('link', { name: 'Stats' })).toHaveAttribute('href', '/courses/1/stats')
  })

  it('calls the next student and marks them helped', async () => {
    const afterCall = taState({ called: [{ ...ana, status: 'called', position: null, called_at: minutesAgo(0) }], waiting: [{ ...ben, position: 1 }] })
    let state = afterCall
    const { calls, user, live } = openCourse({
      'POST /sessions/7/call-next': { body: { ...ana, status: 'called' } },
      'PATCH /entries/11': { body: { ...ana, status: 'helped' } },
      'GET /courses/1/state': () => ({ body: state }),
    })
    live.sendState(taState())

    await user.click(screen.getByRole('button', { name: 'Call next' }))
    expect(await screen.findByText('Called Ana Reyes.')).toBeInTheDocument()
    const calledList = screen.getByRole('region', { name: 'Called' })
    expect(within(calledList).getByText('Ana Reyes')).toBeInTheDocument()

    state = taState({ called: [], waiting: [{ ...ben, position: 1 }] })
    await user.click(screen.getByRole('button', { name: 'Mark Ana Reyes helped' }))

    expect(await screen.findByText('Marked Ana Reyes helped.')).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Called' })).toBeNull()
    expect(calls.filter((call) => call.method !== 'GET')).toEqual([
      { method: 'POST', path: '/sessions/7/call-next', body: undefined },
      { method: 'PATCH', path: '/entries/11', body: { status: 'helped' } },
    ])
  })

  it('marks a no-show', async () => {
    const calledAna = taState({ called: [{ ...ana, status: 'called', called_at: minutesAgo(3) }] })
    const { calls, user, live } = openCourse({
      'PATCH /entries/11': { body: { ...ana, status: 'no_show' } },
      'GET /courses/1/state': { body: taState() },
    })
    live.sendState(calledAna)

    await user.click(screen.getByRole('button', { name: 'Mark Ana Reyes as a no-show' }))

    await waitFor(() =>
      expect(calls.find((call) => call.method === 'PATCH')?.body).toEqual({ status: 'no_show' }),
    )
  })

  it("can't call anyone when no one is waiting", async () => {
    const { live } = openCourse()
    live.sendState(taState({ waiting: [] }))

    expect(screen.getByRole('button', { name: 'Call next' })).toBeDisabled()
    expect(screen.getByText(/No one is waiting yet/)).toBeInTheDocument()
  })

  it('shows the reason when another TA got there first', async () => {
    const { user, live } = openCourse({
      'POST /sessions/7/call-next': { status: 409, body: { detail: 'No one is waiting.' } },
      'GET /courses/1/state': { body: taState({ waiting: [] }) },
    })
    live.sendState(taState())

    await user.click(screen.getByRole('button', { name: 'Call next' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('No one is waiting.')
    expect(screen.getByRole('button', { name: 'Call next' })).toBeDisabled()
  })

  it('asks before closing office hours, with Keep open focused', async () => {
    const calls = openCourse({
      'POST /sessions/7/close': { body: makeSession({ closed_at: minutesAgo(0) }) },
      'GET /courses/1/state': { body: { ...closed, course: ta } },
    })
    calls.live.sendState(taState())

    await calls.user.click(screen.getByRole('button', { name: 'Close office hours' }))
    expect(screen.getByText(/The 2 students still waiting will be taken out of line/)).toBeInTheDocument()
    await waitFor(() => expect(screen.getByRole('button', { name: 'Keep open' })).toHaveFocus())
    await calls.user.click(screen.getByRole('button', { name: 'Close now' }))

    expect(await screen.findByRole('heading', { name: 'Office hours are closed' })).toBeInTheDocument()
    expect(calls.calls.some((call) => call.path === '/sessions/7/close')).toBe(true)
  })

  it('opens office hours', async () => {
    const { calls, user, live } = openCourse({
      'POST /courses/1/sessions': { status: 201, body: makeSession() },
      'GET /courses/1/state': { body: taState({ waiting: [] }) },
    })
    live.sendState({ ...closed, course: ta, queue: { session_id: 7, open: false, called: [], waiting: [] } })

    await user.click(screen.getByRole('button', { name: 'Open office hours' }))

    expect(await screen.findByRole('heading', { name: 'Office hours are open' })).toBeInTheDocument()
    expect(calls.some((call) => call.path === '/courses/1/sessions')).toBe(true)
  })

  it('keeps called students to mark after closing', async () => {
    const { live } = openCourse()
    live.sendState({
      ...closed,
      course: ta,
      queue: { session_id: 7, open: false, called: [{ ...ana, status: 'called' }], waiting: [] },
    })

    expect(screen.getByRole('button', { name: 'Mark Ana Reyes helped' })).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Waiting' })).toBeNull()
  })
})
