import { useCourseState } from '../api/live'
import type { CourseState } from '../api/types'
import { ConnectionBadge } from '../components/ConnectionBadge'
import { PageHeader } from '../components/PageHeader'
import { StudentQueue } from '../components/StudentQueue'
import { studentView } from '../components/studentView'
import { TaQueue } from '../components/TaQueue'
import { Link } from '../components/Link'

const STAFF = new Set(['ta', 'instructor'])

/** The browser tab shows what matters at a glance, even from another tab. */
function tabTitle(state: CourseState): string {
  const { course, queue, spot } = state
  if (STAFF.has(course.role)) {
    const waiting = queue?.waiting.length ?? 0
    return waiting > 0 ? `(${waiting}) ${course.code}` : course.code
  }
  const view = studentView(state)
  if (view === 'called') return `Your turn! ${course.code}`
  if (view === 'waiting' && spot) return `#${spot.ahead + 1} in line, ${course.code}`
  return course.code
}

export function CoursePage({ courseId }: { courseId: number }) {
  const { state, connection, notInCourse, refresh } = useCourseState(courseId)

  if (notInCourse) {
    return (
      <>
        <PageHeader title="Course not found" />
        <section className="card">
          <div className="card-body">
            <p>
              You’re not in this course. To join, open the join link or scan the QR code from your
              instructor.
            </p>
            <p>
              <Link to="/">See your courses</Link>
            </p>
          </div>
        </section>
      </>
    )
  }

  if (state === null) {
    return (
      <p className="loading" role="status">
        Loading the queue…
      </p>
    )
  }

  const { course } = state
  const staff = STAFF.has(course.role)
  return (
    <>
      <PageHeader
        eyebrow={`${course.code} · ${course.term}`}
        title={course.title}
        documentTitle={tabTitle(state)}
      >
        <div className="header-row">
          <ConnectionBadge connection={connection} />
          {staff && (
            <Link className="header-link" to={`/courses/${course.id}/setup`}>
              {course.role === 'instructor' ? 'Course setup and join link' : 'Join link'}
            </Link>
          )}
          {course.role === 'instructor' && (
            <Link className="header-link" to={`/courses/${course.id}/stats`}>
              Stats
            </Link>
          )}
        </div>
      </PageHeader>
      {staff ? (
        <TaQueue state={state} refresh={refresh} />
      ) : (
        <StudentQueue state={state} refresh={refresh} />
      )}
    </>
  )
}
