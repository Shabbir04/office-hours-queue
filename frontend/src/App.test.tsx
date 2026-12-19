import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import App from './App'
import { AFTER_SIGN_IN_KEY } from './pages/SignInPage'
import { FakeWebSocket, makeCourse, makeMe, makeState, mockApi, installFakeWebSocket } from './test/fakes'

// These tests use the app the way people do: by labels, headings and buttons,
// not by CSS classes or component internals.

const SIGNED_OUT = { 'GET /me': { status: 401, body: { detail: 'Sign in to continue.' } } }

function openAt(path: string) {
  window.history.replaceState(null, '', path)
  render(<App />)
  return userEvent.setup()
}

describe('signing in', () => {
  it('asks for a luc.edu email and says where the link went', async () => {
    const calls = mockApi({ ...SIGNED_OUT, 'POST /auth/magic-link': { status: 202, body: {} } })
    const user = openAt('/')

    await user.type(await screen.findByLabelText('Your luc.edu email'), ' Ana@LUC.edu ')
    await user.click(screen.getByRole('button', { name: 'Email me a sign-in link' }))

    const heading = await screen.findByRole('heading', { name: 'Check your inbox' })
    await waitFor(() => expect(heading).toHaveFocus())
    expect(screen.getByText('ana@luc.edu')).toBeInTheDocument()
    expect(screen.getByText(/Open the link in this browser/)).toBeInTheDocument()
    expect(calls.at(-1)).toEqual({
      method: 'POST',
      path: '/auth/magic-link',
      body: { email: 'ana@luc.edu' },
    })
  })

  it('refuses other addresses before sending anything', async () => {
    const calls = mockApi(SIGNED_OUT)
    const user = openAt('/')
    const input = await screen.findByLabelText('Your luc.edu email')

    await user.type(input, 'ana@gmail.com')
    await user.click(screen.getByRole('button', { name: 'Email me a sign-in link' }))

    expect(screen.getByRole('alert')).toHaveTextContent('Use your luc.edu email address')
    expect(input).toHaveFocus()
    expect(input).toHaveAttribute('aria-invalid', 'true')
    expect(calls.map((call) => call.path)).toEqual(['/me'])
  })

  it("shows the server's reason when it says no", async () => {
    mockApi({
      ...SIGNED_OUT,
      'POST /auth/magic-link': {
        status: 429,
        body: { detail: 'Too many sign-in links for this address. Wait a few minutes.' },
      },
    })
    const user = openAt('/')

    await user.type(await screen.findByLabelText('Your luc.edu email'), 'ana@luc.edu')
    await user.click(screen.getByRole('button', { name: 'Email me a sign-in link' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Too many sign-in links')
  })

  it('finishes from the emailed link with a button, then opens the page they wanted', async () => {
    localStorage.setItem(AFTER_SIGN_IN_KEY, '/join/ABCD2345')
    installFakeWebSocket()
    const calls = mockApi({
      ...SIGNED_OUT,
      'POST /auth/verify': { body: makeMe() },
      'POST /courses/join/ABCD2345': { status: 201, body: makeCourse() },
    })
    const user = openAt('/signin#token=one-time-token')

    // Nothing happens until the person presses the button (mail scanners don't).
    await screen.findByRole('heading', { name: 'Finish signing in' })
    expect(calls.map((call) => call.path)).toEqual(['/me'])
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    await waitFor(() => expect(window.location.pathname).toBe('/courses/1'))
    expect(calls.find((call) => call.path === '/auth/verify')?.body).toEqual({
      token: 'one-time-token',
    })
    expect(localStorage.getItem(AFTER_SIGN_IN_KEY)).toBeNull()
    expect(FakeWebSocket.last.url).toBe('ws://localhost:3000/api/v1/courses/1/live')
  })

  it('offers a new link when the emailed one is used up', async () => {
    mockApi({
      ...SIGNED_OUT,
      'POST /auth/verify': {
        status: 400,
        body: { detail: 'This sign-in link has expired or was already used. Ask for a new one.' },
      },
    })
    const user = openAt('/signin#token=used-token')

    await user.click(await screen.findByRole('button', { name: 'Sign in' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('expired or was already used')
    await user.click(screen.getByRole('button', { name: 'Get a new sign-in link' }))

    expect(screen.getByLabelText('Your luc.edu email')).toBeInTheDocument()
    expect(window.location.hash).toBe('')
  })

  it('remembers the page someone was opening, such as a join link', async () => {
    mockApi(SIGNED_OUT)
    openAt('/join/ABCD2345')

    await screen.findByLabelText('Your luc.edu email')
    expect(localStorage.getItem(AFTER_SIGN_IN_KEY)).toBe('/join/ABCD2345')
  })

  it('signs out', async () => {
    const calls = mockApi({
      'GET /me': { body: makeMe() },
      'GET /courses': { body: [] },
      'POST /auth/logout': { status: 204 },
    })
    const user = openAt('/')

    await user.click(await screen.findByRole('button', { name: 'Sign out' }))

    expect(await screen.findByLabelText('Your luc.edu email')).toBeInTheDocument()
    expect(calls.some((call) => call.path === '/auth/logout')).toBe(true)
  })

  it('goes to sign-in when the live queue says the session ended', async () => {
    installFakeWebSocket()
    mockApi({ 'GET /me': { body: makeMe() } })
    openAt('/courses/1')
    await waitFor(() => expect(FakeWebSocket.instances).toHaveLength(1))

    FakeWebSocket.last.serverClose(4401)

    expect(await screen.findByLabelText('Your luc.edu email')).toBeInTheDocument()
  })
})

describe('your courses', () => {
  it('lists your courses with your role, linked to each queue', async () => {
    mockApi({
      'GET /me': { body: makeMe() },
      'GET /courses': {
        body: [makeCourse(), makeCourse({ id: 2, code: 'COMP 271', role: 'ta' })],
      },
    })
    openAt('/')

    const heading = await screen.findByRole('heading', { name: 'Your courses', level: 1 })
    await waitFor(() => expect(heading).toHaveFocus())
    const links = await screen.findAllByRole('link', { name: /COMP/ })
    expect(links.map((link) => link.getAttribute('href'))).toEqual(['/courses/1', '/courses/2'])
    expect(links[1]).toHaveTextContent('TA')
    expect(document.title).toBe('Your courses · Office Hours Queue')
  })

  it('asks once for the name TAs see', async () => {
    const calls = mockApi({
      'GET /me': { body: makeMe({ name: null }) },
      'GET /courses': { body: [] },
      'PATCH /me': (body) => ({ body: makeMe({ name: (body as { name: string }).name }) }),
    })
    const user = openAt('/')

    await user.type(await screen.findByLabelText('Your name'), '  Ana Reyes ')
    await user.click(screen.getByRole('button', { name: 'Save name' }))

    await waitFor(() =>
      expect(screen.queryByRole('heading', { name: 'What should TAs call you?' })).toBeNull(),
    )
    expect(calls.find((call) => call.method === 'PATCH')?.body).toEqual({ name: 'Ana Reyes' })
  })

  it('creates a course and opens its setup page', async () => {
    const calls = mockApi({
      'GET /me': { body: makeMe() },
      'GET /courses': { body: [] },
      'POST /courses': { status: 201, body: makeCourse({ id: 5, role: 'instructor' }) },
      'GET /courses/5': { body: makeCourse({ id: 5, role: 'instructor', join_code: 'ABCD2345' }) },
      'GET /courses/5/tas': { body: [] },
    })
    const user = openAt('/')

    await user.type(await screen.findByLabelText('Course code'), 'COMP 330')
    await user.type(screen.getByLabelText('Course title'), 'Software Engineering')
    await user.click(screen.getByRole('button', { name: 'Create course' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Fill in the term.')
    expect(screen.getByLabelText('Term')).toHaveFocus()
    await user.type(screen.getByLabelText('Term'), 'Spring 2027')
    await user.click(screen.getByRole('button', { name: 'Create course' }))

    expect(await screen.findByRole('heading', { name: 'Join link' })).toBeInTheDocument()
    expect(window.location.pathname).toBe('/courses/5/setup')
    expect(calls.find((call) => call.path === '/courses' && call.method === 'POST')?.body).toEqual(
      { code: 'COMP 330', title: 'Software Engineering', term: 'Spring 2027' },
    )
  })

  it('joins a course from its join link and opens the queue', async () => {
    installFakeWebSocket()
    mockApi({
      'GET /me': { body: makeMe() },
      'POST /courses/join/ABCD2345': { status: 201, body: makeCourse({ id: 4 }) },
    })
    openAt('/join/ABCD2345')

    await waitFor(() => expect(window.location.pathname).toBe('/courses/4'))
    FakeWebSocket.last.sendState(makeState({ course: makeCourse({ id: 4 }) }))
    expect(await screen.findByRole('heading', { name: 'Join the queue' })).toBeInTheDocument()
  })

  it('says so when a join link is wrong', async () => {
    mockApi({
      'GET /me': { body: makeMe() },
      'POST /courses/join/WRONG': { status: 404, body: { detail: 'No course has that join code.' } },
    })
    openAt('/join/WRONG')

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'No course has that join code. Check the link with your instructor.',
    )
  })

  it('offers to try again when the server is down', async () => {
    mockApi({ 'GET /me': { status: 503, body: null } })
    openAt('/')

    expect(await screen.findByRole('alert')).toHaveTextContent('Something went wrong on the server')
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
  })
})

describe('the feedback link', () => {
  it('is there before signing in, for when the sign-in email never comes', async () => {
    mockApi(SIGNED_OUT)
    openAt('/')
    const link = await screen.findByRole('link', { name: /^Send feedback/ })
    expect(link).toHaveTextContent('Send feedback (opens GitHub in a new tab)')
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
    expect(new URL(link.getAttribute('href')!).searchParams.get('page')).toBe('/')
  })

  it("names the page, but not a join link's code", async () => {
    mockApi(SIGNED_OUT)
    openAt('/join/AB12CD')
    const link = await screen.findByRole('link', { name: /Send feedback/ })
    expect(new URL(link.getAttribute('href')!).searchParams.get('page')).toBe('/join/(code hidden)')
    expect(link.getAttribute('href')).not.toContain('AB12CD')
  })
})
