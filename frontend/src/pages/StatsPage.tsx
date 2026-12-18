import { useEffect, useId, useState } from 'react'
import { ApiError, api } from '../api/client'
import type { Course, CourseStats, StatsPeriod } from '../api/types'
import { PageHeader } from '../components/PageHeader'
import { Link } from '../components/Link'
import { hourRange } from '../time'

function minutes(value: number | null): string {
  if (value === null) return 'Nobody called yet'
  return `${value.toFixed(1)} min`
}

const ROWS: { label: string; value: (period: StatsPeriod) => string }[] = [
  { label: 'Office hours held', value: (p) => String(p.sessions) },
  { label: 'Times students joined the line', value: (p) => String(p.joined) },
  { label: 'Students helped', value: (p) => String(p.students_helped) },
  { label: 'Visits marked helped', value: (p) => String(p.visits_helped) },
  { label: 'No-shows', value: (p) => String(p.no_shows) },
  { label: 'Average wait to be called', value: (p) => minutes(p.average_wait_minutes) },
]

function NumbersCard({ stats }: { stats: CourseStats }) {
  const id = useId()
  return (
    <section className="card" aria-labelledby={id}>
      <div className="card-header">
        <div>
          <h2 id={id}>Numbers</h2>
          <p className="card-desc">
            Students helped counts each student once, however many visits they had. Wait time runs
            from joining the line to being called.
          </p>
        </div>
      </div>
      <div className="table-wrap">
        <table className="stats-table">
          <thead>
            <tr>
              <td />
              <th scope="col">Last 7 days</th>
              <th scope="col">All time</th>
            </tr>
          </thead>
          <tbody>
            {ROWS.map((row) => (
              <tr key={row.label}>
                <th scope="row">{row.label}</th>
                <td>{row.value(stats.last_week)}</td>
                <td>{row.value(stats.all_time)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

function BusiestHoursCard({ stats }: { stats: CourseStats }) {
  const id = useId()
  const lastWeek = new Map(stats.last_week.busiest_hours.map((h) => [h.hour, h.students]))
  const allTime = stats.all_time.busiest_hours
  const most = Math.max(1, ...allTime.map((h) => h.students))
  const zone = stats.timezone === 'America/Chicago' ? 'Chicago time' : stats.timezone

  return (
    <section className="card" aria-labelledby={id}>
      <div className="card-header">
        <div>
          <h2 id={id}>Busiest hours</h2>
          <p className="card-desc">When students joined the line, in {zone}.</p>
        </div>
      </div>
      {allTime.length === 0 ? (
        <p className="empty">No one has joined the line yet.</p>
      ) : (
        <div className="table-wrap">
          <table className="stats-table">
            <thead>
              <tr>
                <th scope="col">Hour</th>
                <th scope="col">Last 7 days</th>
                <th scope="col">All time</th>
              </tr>
            </thead>
            <tbody>
              {allTime.map(({ hour, students }) => (
                <tr key={hour}>
                  <th scope="row">{hourRange(hour)}</th>
                  <td>{lastWeek.get(hour) ?? 0}</td>
                  <td>
                    <span className="bar-cell">
                      <span
                        className="bar"
                        style={{ width: `${(students / most) * 100}%` }}
                        aria-hidden="true"
                      />
                      {students}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

export function StatsPage({ courseId }: { courseId: number }) {
  const [course, setCourse] = useState<Course | null>(null)
  const [stats, setStats] = useState<CourseStats | null>(null)
  const [problem, setProblem] = useState<string | null>(null)

  useEffect(() => {
    api<Course>('GET', `/courses/${courseId}`)
      .then((found) => {
        setCourse(found)
        if (found.role !== 'instructor') return
        return api<CourseStats>('GET', `/courses/${courseId}/stats`).then(setStats)
      })
      .catch((error: ApiError) =>
        setProblem(error.status === 404 ? 'You’re not in this course.' : error.message),
      )
  }, [courseId])

  if (problem) {
    return (
      <>
        <PageHeader title="Course stats" />
        <p className="field-error">{problem}</p>
      </>
    )
  }
  if (course !== null && course.role !== 'instructor') {
    return (
      <>
        <PageHeader title="Course stats" />
        <p>Only the course’s instructor can see its numbers.</p>
        <p>
          <Link to={`/courses/${course.id}`}>Back to the queue</Link>
        </p>
      </>
    )
  }
  if (course === null || stats === null) {
    return (
      <p className="loading" role="status">
        Loading the numbers…
      </p>
    )
  }

  return (
    <>
      <PageHeader
        eyebrow={`${course.code} · ${course.term}`}
        title="Course stats"
        documentTitle={`Stats · ${course.code}`}
      >
        <div className="header-row">
          <Link className="header-link" to={`/courses/${course.id}`}>
            Back to the queue
          </Link>
        </div>
      </PageHeader>
      <div className="stack">
        <NumbersCard stats={stats} />
        <BusiestHoursCard stats={stats} />
      </div>
    </>
  )
}
