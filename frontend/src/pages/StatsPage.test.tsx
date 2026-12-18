import { render, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { CourseStats, StatsPeriod } from '../api/types'
import { makeCourse, mockApi } from '../test/fakes'
import { StatsPage } from './StatsPage'

const nothing: StatsPeriod = {
  sessions: 0,
  joined: 0,
  students_helped: 0,
  visits_helped: 0,
  no_shows: 0,
  average_wait_minutes: null,
  busiest_hours: [],
}

const stats: CourseStats = {
  timezone: 'America/Chicago',
  last_week: {
    sessions: 2,
    joined: 5,
    students_helped: 2,
    visits_helped: 3,
    no_shows: 0,
    average_wait_minutes: 6,
    busiest_hours: [{ hour: 14, students: 3 }],
  },
  all_time: {
    sessions: 3,
    joined: 7,
    students_helped: 2,
    visits_helped: 4,
    no_shows: 1,
    average_wait_minutes: 9.6,
    busiest_hours: [
      { hour: 9, students: 2 },
      { hour: 14, students: 5 },
    ],
  },
}

const instructorCourse = makeCourse({ role: 'instructor', join_code: 'ABCD2345' })

function rowsOf(table: HTMLElement): string[][] {
  return within(table)
    .getAllByRole('row')
    .map((row) => [...row.querySelectorAll('th, td')].map((cell) => cell.textContent ?? ''))
}

describe('the stats page', () => {
  it('shows the last 7 days beside all time', async () => {
    mockApi({ 'GET /courses/1': { body: instructorCourse }, 'GET /courses/1/stats': { body: stats } })
    render(<StatsPage courseId={1} />)

    const heading = await screen.findByRole('heading', { level: 1, name: 'Course stats' })
    // The heading can appear a moment before the effect that focuses it runs.
    await waitFor(() => expect(heading).toHaveFocus())
    expect(document.title).toBe('Stats · COMP 330 · Office Hours Queue')
    const [numbers, hours] = screen.getAllByRole('table')
    expect(rowsOf(numbers)).toEqual([
      ['', 'Last 7 days', 'All time'],
      ['Office hours held', '2', '3'],
      ['Times students joined the line', '5', '7'],
      ['Students helped', '2', '2'],
      ['Visits marked helped', '3', '4'],
      ['No-shows', '0', '1'],
      ['Average wait to be called', '6.0 min', '9.6 min'],
    ])
    expect(rowsOf(hours)).toEqual([
      ['Hour', 'Last 7 days', 'All time'],
      ['9 to 10 AM', '0', '2'],
      ['2 to 3 PM', '3', '5'],
    ])
    expect(screen.getByText('When students joined the line, in Chicago time.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Back to the queue' })).toHaveAttribute('href', '/courses/1')
  })

  it('says when there is nothing to count yet', async () => {
    mockApi({
      'GET /courses/1': { body: instructorCourse },
      'GET /courses/1/stats': { body: { timezone: 'America/Chicago', last_week: nothing, all_time: nothing } },
    })
    render(<StatsPage courseId={1} />)

    expect(await screen.findByText('No one has joined the line yet.')).toBeInTheDocument()
    expect(screen.getAllByRole('table')).toHaveLength(1)
    expect(screen.getAllByText('Nobody called yet')).toHaveLength(2)
  })

  it.each(['ta', 'student'] as const)('tells a %s only the instructor can see it, without asking', async (role) => {
    // No stats route: setup.ts fails the test if the page asks for the stats anyway.
    mockApi({ 'GET /courses/1': { body: makeCourse({ role }) } })
    render(<StatsPage courseId={1} />)

    expect(await screen.findByText('Only the course’s instructor can see its numbers.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Back to the queue' })).toHaveAttribute('href', '/courses/1')
  })

  it('says so when you are not in the course', async () => {
    mockApi({ 'GET /courses/1': { status: 404, body: { detail: 'Course not found.' } } })
    render(<StatsPage courseId={1} />)

    expect(await screen.findByText('You’re not in this course.')).toBeInTheDocument()
  })
})
