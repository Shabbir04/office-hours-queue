import { type FormEvent, useEffect, useId, useState } from 'react'
import { ApiError, api } from '../api/client'
import type { Course, Member } from '../api/types'
import { JoinIcon, UsersIcon } from '../components/Icons'
import { PageHeader } from '../components/PageHeader'
import { QrCode } from '../components/QrCode'
import { Link } from '../components/Link'

/** "ABCD2345" read aloud as "ABCD 2345". */
function spacedCode(code: string): string {
  return code.replace(/(.{4})(?=.)/g, '$1 ')
}

function JoinLinkCard({ course }: { course: Course }) {
  const [copied, setCopied] = useState<string | null>(null)
  const ids = useId()
  const link = `${window.location.origin}/join/${course.join_code}`

  async function copy() {
    try {
      await navigator.clipboard.writeText(link)
      setCopied('Join link copied.')
    } catch {
      setCopied('Couldn’t copy. Select the link and copy it yourself.')
    }
  }

  return (
    <section className="card" aria-labelledby={`${ids}-heading`}>
      <div className="card-header">
        <span className="card-icon">
          <JoinIcon />
        </span>
        <div>
          <h2 id={`${ids}-heading`}>Join link</h2>
          <p className="card-desc">
            Share it with students, or show the QR code in class. They sign in with their luc.edu
            email and land in this course.
          </p>
        </div>
      </div>
      <div className="card-body">
        <div>
          <label className="field-label" htmlFor={`${ids}-link`}>
            Link
          </label>
          <div className="copy-row">
            <input
              id={`${ids}-link`}
              className="input"
              type="text"
              readOnly
              value={link}
              onFocus={(event) => event.target.select()}
            />
            <button type="button" className="btn btn-outline" onClick={copy}>
              Copy link
            </button>
          </div>
          <p role="status" className="counter">
            {copied}
          </p>
        </div>
        <div className="qr-block">
          <QrCode text={link} label={`QR code for the ${course.code} join link`} />
          <p>
            Join code <strong className="join-code">{spacedCode(course.join_code ?? '')}</strong>
          </p>
        </div>
      </div>
    </section>
  )
}

function TasCard({ course }: { course: Course }) {
  const [tas, setTas] = useState<Member[] | null>(null)
  const [email, setEmail] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const ids = useId()

  // Bumped after adding or removing a TA, to read the list again.
  const [version, setVersion] = useState(0)

  useEffect(() => {
    api<Member[]>('GET', `/courses/${course.id}/tas`)
      .then(setTas)
      .catch((problem: Error) => setError(problem.message))
  }, [course.id, version])

  async function add(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError(null)
    setMessage(null)
    const address = email.trim().toLowerCase()
    if (!address.endsWith('@luc.edu')) {
      setError('Use their luc.edu email address.')
      return
    }
    setBusy(true)
    try {
      await api('POST', `/courses/${course.id}/tas`, { email: address })
      setEmail('')
      setMessage(`${address} is now a TA. They can sign in with that address.`)
      setVersion((v) => v + 1)
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Couldn’t add that TA.')
    } finally {
      setBusy(false)
    }
  }

  async function remove(ta: Member) {
    setError(null)
    setMessage(null)
    try {
      await api('DELETE', `/courses/${course.id}/members/${ta.user_id}`)
      setMessage(`${ta.email} is no longer in this course.`)
      setVersion((v) => v + 1)
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Couldn’t remove that TA.')
    }
  }

  return (
    <section className="card" aria-labelledby={`${ids}-heading`}>
      <div className="card-header">
        <span className="card-icon">
          <UsersIcon />
        </span>
        <div>
          <h2 id={`${ids}-heading`}>TAs</h2>
          <p className="card-desc">TAs can open office hours and call students.</p>
        </div>
      </div>
      <div className="card-body">
        {tas === null ? (
          <p className="empty">Loading…</p>
        ) : tas.length === 0 ? (
          <p className="empty">No TAs yet.</p>
        ) : (
          <ul className="entries">
            {tas.map((ta) => (
              <li key={ta.user_id} className="entry">
                <div className="entry-main">
                  <p className="entry-name">{ta.name ?? ta.email}</p>
                  {ta.name && <p className="entry-meta">{ta.email}</p>}
                </div>
                <button
                  type="button"
                  className="btn btn-outline btn-small"
                  aria-label={`Remove ${ta.name ?? ta.email}`}
                  onClick={() => remove(ta)}
                >
                  Remove
                </button>
              </li>
            ))}
          </ul>
        )}

        <form onSubmit={add} noValidate>
          <label className="field-label" htmlFor={`${ids}-email`}>
            Add a TA by their luc.edu email
          </label>
          <div className="copy-row">
            <input
              id={`${ids}-email`}
              className="input"
              type="email"
              autoComplete="off"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              placeholder="name@luc.edu"
              aria-invalid={error ? true : undefined}
              aria-describedby={error ? `${ids}-error` : undefined}
            />
            <button type="submit" className="btn btn-primary" disabled={busy}>
              {busy ? 'Adding…' : 'Add TA'}
            </button>
          </div>
        </form>
        {error && (
          <p id={`${ids}-error`} role="alert" className="field-error">
            {error}
          </p>
        )}
        <p role="status" className="counter">
          {message}
        </p>
      </div>
    </section>
  )
}

export function SetupPage({ courseId }: { courseId: number }) {
  const [course, setCourse] = useState<Course | null>(null)
  const [problem, setProblem] = useState<string | null>(null)

  useEffect(() => {
    api<Course>('GET', `/courses/${courseId}`)
      .then(setCourse)
      .catch((error: ApiError) =>
        setProblem(error.status === 404 ? 'You’re not in this course.' : error.message),
      )
  }, [courseId])

  if (problem) {
    return (
      <>
        <PageHeader title="Course setup" />
        <p className="field-error">{problem}</p>
      </>
    )
  }
  if (course === null) {
    return (
      <p className="loading" role="status">
        Loading…
      </p>
    )
  }
  if (course.role === 'student') {
    return (
      <>
        <PageHeader title="Course setup" />
        <p>Only the course’s TAs and instructor can see this page.</p>
        <p>
          <Link to={`/courses/${course.id}`}>Back to the queue</Link>
        </p>
      </>
    )
  }

  return (
    <>
      <PageHeader eyebrow={`${course.code} · ${course.term}`} title={course.title}>
        <div className="header-row">
          <Link className="header-link" to={`/courses/${course.id}`}>
            Back to the queue
          </Link>
        </div>
      </PageHeader>
      <div className="stack">
        <JoinLinkCard course={course} />
        {course.role === 'instructor' && <TasCard course={course} />}
      </div>
    </>
  )
}
