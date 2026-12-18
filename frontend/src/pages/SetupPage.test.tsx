import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import type { Member } from '../api/types'
import { makeCourse, mockApi } from '../test/fakes'
import { SetupPage } from './SetupPage'

const instructorCourse = makeCourse({ role: 'instructor', join_code: 'ABCD2345' })
const sam: Member = { user_id: 9, email: 'sam@luc.edu', name: 'Sam Patel', role: 'ta' }

function openSetup(routes: Parameters<typeof mockApi>[0]) {
  const calls = mockApi(routes)
  const user = userEvent.setup() // also gives the page a clipboard to write to
  render(<SetupPage courseId={1} />)
  return { calls, user }
}

describe('the course setup page', () => {
  it('shows the join link, its QR code and the join code', async () => {
    openSetup({ 'GET /courses/1': { body: instructorCourse }, 'GET /courses/1/tas': { body: [] } })

    expect(await screen.findByLabelText('Link')).toHaveValue('http://localhost:3000/join/ABCD2345')
    const qr = screen.getByRole('img', { name: 'QR code for the COMP 330 join link' })
    expect(qr.querySelector('path')?.getAttribute('d')).toMatch(/^M\d+ \d+h1v1h-1z/)
    expect(screen.getByText('ABCD 2345')).toBeInTheDocument()
  })

  it('copies the join link and says so', async () => {
    const { user } = openSetup({
      'GET /courses/1': { body: instructorCourse },
      'GET /courses/1/tas': { body: [] },
    })

    await user.click(await screen.findByRole('button', { name: 'Copy link' }))

    expect(await navigator.clipboard.readText()).toBe('http://localhost:3000/join/ABCD2345')
    expect(screen.getByText('Join link copied.')).toHaveAttribute('role', 'status')
  })

  it('adds a TA by luc.edu email and lists them', async () => {
    let tas: Member[] = []
    const { calls, user } = openSetup({
      'GET /courses/1': { body: instructorCourse },
      'GET /courses/1/tas': () => ({ body: tas }),
      'POST /courses/1/tas': (body) => {
        tas = [{ ...sam, email: (body as { email: string }).email }]
        return { status: 201, body: tas[0] }
      },
    })
    const input = await screen.findByLabelText('Add a TA by their luc.edu email')

    await user.type(input, 'sam@gmail.com')
    await user.click(screen.getByRole('button', { name: 'Add TA' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Use their luc.edu email address.')

    await user.clear(input)
    await user.type(input, ' Sam@LUC.edu ')
    await user.click(screen.getByRole('button', { name: 'Add TA' }))

    expect(await screen.findByText('Sam Patel')).toBeInTheDocument()
    expect(input).toHaveValue('')
    expect(calls.find((call) => call.method === 'POST')?.body).toEqual({ email: 'sam@luc.edu' })
  })

  it('removes a TA', async () => {
    let tas = [sam]
    const { calls, user } = openSetup({
      'GET /courses/1': { body: instructorCourse },
      'GET /courses/1/tas': () => ({ body: tas }),
      'DELETE /courses/1/members/9': () => {
        tas = []
        return { status: 204 }
      },
    })
    const region = await screen.findByRole('region', { name: 'TAs' })

    await user.click(await within(region).findByRole('button', { name: 'Remove Sam Patel' }))

    expect(await within(region).findByText('No TAs yet.')).toBeInTheDocument()
    expect(calls.some((call) => call.method === 'DELETE')).toBe(true)
  })

  it('shows TAs the join link but not the TA list', async () => {
    openSetup({ 'GET /courses/1': { body: makeCourse({ role: 'ta', join_code: 'ABCD2345' }) } })

    expect(await screen.findByRole('heading', { name: 'Join link' })).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByRole('heading', { name: 'TAs' })).toBeNull())
  })

  it('keeps students out', async () => {
    openSetup({ 'GET /courses/1': { body: makeCourse() } })

    expect(
      await screen.findByText('Only the course’s TAs and instructor can see this page.'),
    ).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Join link' })).toBeNull()
  })
})
