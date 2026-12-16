import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import * as queueApi from './api/queue'
import App from './App'

// These tests use the app the way a student would: by labels and buttons,
// not by CSS classes or component internals.

async function joinAs(topic: string, place: 'In the room' | 'On Zoom') {
  const user = userEvent.setup()
  render(<App />)
  await user.click(screen.getByRole('radio', { name: place }))
  await user.type(screen.getByLabelText('What do you need help with?'), topic)
  await user.click(screen.getByRole('button', { name: 'Join the queue' }))
  return user
}

describe('joining the queue', () => {
  it("shows the student's spot after they join", async () => {
    await joinAs('Lab 4, question 2', 'On Zoom')

    const heading = await screen.findByRole('heading', { name: "You're in line" })
    expect(heading).toHaveFocus()
    expect(screen.getByText(/You're number/)).toHaveTextContent("You're number 3 in line")
    expect(screen.getByText('2 people are ahead of you.')).toBeInTheDocument()
    expect(screen.getByText('Lab 4, question 2')).toBeInTheDocument()
    expect(screen.getByText('On Zoom')).toBeInTheDocument()
  })

  it('sends the trimmed topic and the chosen place', async () => {
    const joinSpy = vi.spyOn(queueApi, 'joinQueue')

    await joinAs('  Recursion help  ', 'In the room')

    await screen.findByRole('heading', { name: "You're in line" })
    expect(joinSpy).toHaveBeenCalledWith({ topic: 'Recursion help', place: 'in_person' })
  })

  it('shows both errors and stays on the form when nothing is filled in', async () => {
    const user = userEvent.setup()
    render(<App />)

    await user.click(screen.getByRole('button', { name: 'Join the queue' }))

    expect(screen.getByText('Choose where you are: in the room or on Zoom.')).toBeInTheDocument()
    expect(screen.getByText('Tell the TA what you need help with.')).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: 'In the room' })).toHaveFocus()
    expect(screen.getByRole('heading', { name: 'Join the queue' })).toBeInTheDocument()
  })

  it('clears each error as soon as the student fixes that field', async () => {
    const user = userEvent.setup()
    render(<App />)
    await user.click(screen.getByRole('button', { name: 'Join the queue' }))

    await user.click(screen.getByRole('radio', { name: 'On Zoom' }))
    expect(screen.queryByText('Choose where you are: in the room or on Zoom.')).not.toBeInTheDocument()
    expect(screen.getByText('Tell the TA what you need help with.')).toBeInTheDocument()

    const topic = screen.getByLabelText('What do you need help with?')
    await user.type(topic, '  ')
    expect(screen.getByText('Tell the TA what you need help with.')).toBeInTheDocument()
    await user.type(topic, 'Lab 4')
    expect(screen.queryByText('Tell the TA what you need help with.')).not.toBeInTheDocument()
    expect(topic).not.toHaveAttribute('aria-invalid')
  })

  it('rejects a topic that is only spaces', async () => {
    const user = userEvent.setup()
    render(<App />)

    await user.click(screen.getByRole('radio', { name: 'On Zoom' }))
    const topic = screen.getByLabelText('What do you need help with?')
    await user.type(topic, '   ')
    await user.click(screen.getByRole('button', { name: 'Join the queue' }))

    expect(screen.getByText('Tell the TA what you need help with.')).toBeInTheDocument()
    expect(topic).toHaveAttribute('aria-invalid', 'true')
    expect(topic).toHaveFocus()
  })

  it('stops the topic at 200 characters', async () => {
    const user = userEvent.setup()
    render(<App />)

    const topic = screen.getByLabelText('What do you need help with?')
    await user.click(topic)
    await user.paste('a'.repeat(250))

    expect(topic).toHaveValue('a'.repeat(200))
    expect(screen.getByText('200/200 characters')).toBeInTheDocument()
  })

  it('shows an error and lets the student retry when joining fails', async () => {
    vi.spyOn(queueApi, 'joinQueue').mockRejectedValueOnce(new Error('network down'))

    await joinAs('Lab 4', 'In the room')

    expect(await screen.findByRole('alert')).toHaveTextContent("Couldn't join the queue")
    expect(screen.getByRole('button', { name: 'Join the queue' })).toBeEnabled()
  })
})

describe('leaving the queue', () => {
  it('returns to the join form with an empty topic', async () => {
    const user = await joinAs('Lab 4', 'In the room')
    await screen.findByRole('heading', { name: "You're in line" })

    await user.click(screen.getByRole('button', { name: 'Leave the queue' }))

    const heading = await screen.findByRole('heading', { name: 'Join the queue' })
    expect(heading).toHaveFocus()
    expect(screen.getByLabelText('What do you need help with?')).toHaveValue('')
  })
})
