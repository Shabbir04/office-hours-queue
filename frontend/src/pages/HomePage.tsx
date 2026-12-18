import { type FormEvent, useEffect, useId, useState } from 'react'
import { api } from '../api/client'
import type { Course, Me, Role } from '../api/types'
import { JoinIcon, UsersIcon } from '../components/Icons'
import { PageHeader } from '../components/PageHeader'
import { Link } from '../components/Link'
import { navigate } from '../router'

const ROLE_LABELS: Record<Role, string> = {
  student: 'Student',
  ta: 'TA',
  instructor: 'Instructor',
}

interface HomePageProps {
  me: Me
  onMe: (me: Me) => void
}

/** Ask once for the name TAs see, since a bare email is hard to call out in a room. */
function NameCard({ onMe }: { onMe: (me: Me) => void }) {
  const [name, setName] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const ids = useId()

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (name.trim() === '') {
      setError('Enter the name you go by.')
      return
    }
    setSaving(true)
    try {
      onMe(await api<Me>('PATCH', '/me', { name: name.trim() }))
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Couldn’t save your name.')
      setSaving(false)
    }
  }

  return (
    <section className="card" aria-labelledby={`${ids}-heading`}>
      <div className="card-header">
        <span className="card-icon">
          <UsersIcon />
        </span>
        <div>
          <h2 id={`${ids}-heading`}>What should TAs call you?</h2>
          <p className="card-desc">TAs see this name when you’re in line.</p>
        </div>
      </div>
      <form onSubmit={save} noValidate>
        <div className="card-body">
          <div>
            <label className="field-label" htmlFor={`${ids}-name`}>
              Your name
            </label>
            <input
              id={`${ids}-name`}
              className="input"
              type="text"
              autoComplete="name"
              maxLength={100}
              value={name}
              onChange={(event) => setName(event.target.value)}
              aria-invalid={error ? true : undefined}
              aria-describedby={error ? `${ids}-error` : undefined}
            />
            {error && (
              <p id={`${ids}-error`} className="field-error" role="alert">
                {error}
              </p>
            )}
          </div>
        </div>
        <div className="card-footer">
          <button type="submit" className="btn btn-primary" disabled={saving}>
            {saving ? 'Saving…' : 'Save name'}
          </button>
        </div>
      </form>
    </section>
  )
}

const EMPTY_COURSE = { code: '', title: '', term: '' }
type CourseFields = typeof EMPTY_COURSE

function CreateCourseCard() {
  const [fields, setFields] = useState<CourseFields>(EMPTY_COURSE)
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const ids = useId()

  const inputs: { key: keyof CourseFields; label: string; placeholder: string; max: number }[] = [
    { key: 'code', label: 'Course code', placeholder: 'COMP 330', max: 20 },
    { key: 'title', label: 'Course title', placeholder: 'Software Engineering', max: 200 },
    { key: 'term', label: 'Term', placeholder: 'Spring 2027', max: 40 },
  ]

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const missing = inputs.find(({ key }) => fields[key].trim() === '')
    if (missing) {
      setError(`Fill in the ${missing.label.toLowerCase()}.`)
      document.getElementById(`${ids}-${missing.key}`)?.focus()
      return
    }
    setError(null)
    setSaving(true)
    try {
      const course = await api<Course>('POST', '/courses', {
        code: fields.code.trim(),
        title: fields.title.trim(),
        term: fields.term.trim(),
      })
      navigate(`/courses/${course.id}/setup`)
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Couldn’t create the course.')
      setSaving(false)
    }
  }

  return (
    <section className="card" aria-labelledby={`${ids}-heading`}>
      <div className="card-header">
        <span className="card-icon">
          <JoinIcon />
        </span>
        <div>
          <h2 id={`${ids}-heading`}>Create a course</h2>
          <p className="card-desc">
            For instructors. You get a join link and QR code to share with students.
          </p>
        </div>
      </div>
      <form onSubmit={create} noValidate>
        <div className="card-body">
          {inputs.map(({ key, label, placeholder, max }) => (
            <div key={key}>
              <label className="field-label" htmlFor={`${ids}-${key}`}>
                {label}
              </label>
              <input
                id={`${ids}-${key}`}
                className="input"
                type="text"
                maxLength={max}
                placeholder={placeholder}
                value={fields[key]}
                onChange={(event) =>
                  setFields((current) => ({ ...current, [key]: event.target.value }))
                }
              />
            </div>
          ))}
          {error && (
            <p className="field-error" role="alert">
              {error}
            </p>
          )}
        </div>
        <div className="card-footer">
          <button type="submit" className="btn btn-primary" disabled={saving}>
            {saving ? 'Creating…' : 'Create course'}
          </button>
        </div>
      </form>
    </section>
  )
}

export function HomePage({ me, onMe }: HomePageProps) {
  const [courses, setCourses] = useState<Course[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api<Course[]>('GET', '/courses')
      .then(setCourses)
      .catch((problem: Error) => setError(problem.message))
  }, [])

  return (
    <>
      <PageHeader eyebrow={me.name ?? me.email} title="Your courses" />
      <div className="stack">
        {me.name === null && <NameCard onMe={onMe} />}

        {error && (
          <p className="field-error alert-box" role="alert">
            {error}
          </p>
        )}
        {courses === null && !error && (
          <p className="loading" role="status">
            Loading your courses…
          </p>
        )}
        {courses?.length === 0 && (
          <p className="empty-page">
            You’re not in any courses yet. Students: open the join link or scan the QR code from
            your instructor. Instructors: create your course below.
          </p>
        )}
        {courses && courses.length > 0 && (
          <ul className="course-list">
            {courses.map((course) => (
              <li key={course.id}>
                <Link className="course-link" to={`/courses/${course.id}`}>
                  <span className="course-code">{course.code}</span>
                  <span className="course-title">{course.title}</span>
                  <span className="course-meta">
                    {course.term} · {ROLE_LABELS[course.role]}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}

        <CreateCourseCard />
      </div>
    </>
  )
}
