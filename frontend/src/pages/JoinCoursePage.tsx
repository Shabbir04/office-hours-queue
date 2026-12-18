import { useEffect, useRef, useState } from 'react'
import { ApiError, api } from '../api/client'
import type { Course } from '../api/types'
import { PageHeader } from '../components/PageHeader'
import { Link } from '../components/Link'
import { navigate } from '../router'

/**
 * Opened from the join link or QR code. Joins at once: joining twice is harmless,
 * and a student scanning a code in a busy room shouldn't need one more tap.
 */
export function JoinCoursePage({ code }: { code: string }) {
  const [problem, setProblem] = useState<string | null>(null)
  const started = useRef(false)

  useEffect(() => {
    if (started.current) return // React runs effects twice in development
    started.current = true
    api<Course>('POST', `/courses/join/${encodeURIComponent(code)}`)
      .then((course) => navigate(`/courses/${course.id}`, { replace: true }))
      .catch((error: ApiError) =>
        setProblem(
          error.status === 404
            ? 'No course has that join code. Check the link with your instructor.'
            : error.message,
        ),
      )
  }, [code])

  return (
    <>
      <PageHeader title="Joining the course" />
      {problem ? (
        <div className="stack">
          <p className="field-error alert-box" role="alert">
            {problem}
          </p>
          <p>
            <Link to="/">See your courses</Link>
          </p>
        </div>
      ) : (
        <p className="loading" role="status">
          Joining…
        </p>
      )}
    </>
  )
}
