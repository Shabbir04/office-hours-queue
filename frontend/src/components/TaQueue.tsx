import { useId, useRef, useState } from 'react'
import { callNext, closeSession, finishEntry, openSession, PLACE_LABELS } from '../api/queue'
import type { CourseState, Entry } from '../api/types'
import { ago, clockTime, useNow, waitingFor } from '../time'
import { BellIcon, ClockIcon, QueueIcon } from './Icons'

interface TaQueueProps {
  state: CourseState
  refresh: () => Promise<void>
}

function who(entry: Entry): string {
  return entry.student_name ?? entry.student_email
}

function waitingSummary(count: number): string {
  if (count === 0) return 'No one is waiting.'
  if (count === 1) return '1 student is waiting.'
  return `${count} students are waiting.`
}

/**
 * Runs one action at a time, refreshes the queue afterwards, and keeps the last
 * error and the last success message for the screen to show.
 */
function useActions(refresh: () => Promise<void>) {
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState<string | null>(null)

  async function run(name: string, action: () => Promise<string | void>) {
    setBusy(name)
    setError(null)
    setDone(null)
    try {
      const message = await action()
      setDone(message ?? null)
      await refresh()
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'That didn’t work. Try again.')
      // The queue may have changed under us (another TA called the same student, say).
      await refresh().catch(() => {})
    } finally {
      setBusy(null)
    }
  }
  return { busy, error, done, run }
}

/** The TA's screen: open or close office hours, call the next student, mark them. */
export function TaQueue({ state, refresh }: TaQueueProps) {
  const { course, session, queue } = state
  const open = session !== null && session.closed_at === null
  const waiting = queue?.waiting ?? []
  const called = queue?.called ?? []
  const { busy, error, done, run } = useActions(refresh)
  const [confirmingClose, setConfirmingClose] = useState(false)
  const keepOpenRef = useRef<HTMLButtonElement>(null)
  const now = useNow()
  const ids = useId()

  function askToClose() {
    setConfirmingClose(true)
    // Focus the safe choice, so pressing Enter twice doesn't close by accident.
    requestAnimationFrame(() => keepOpenRef.current?.focus())
  }

  return (
    <div className="stack">
      <p role="status" className="notice">
        {done}
      </p>
      {error && (
        <p role="alert" className="field-error alert-box">
          {error}
        </p>
      )}

      <section className="card" aria-labelledby={`${ids}-session`}>
        <div className="card-header">
          <span className="card-icon">
            <ClockIcon />
          </span>
          <div>
            <h2 id={`${ids}-session`}>
              {open ? 'Office hours are open' : 'Office hours are closed'}
            </h2>
            <p className="card-desc" aria-live="polite">
              {open && session
                ? `Open since ${clockTime(session.opened_at)}. ${waitingSummary(waiting.length)}`
                : 'Students can join the queue once you open office hours.'}
            </p>
          </div>
        </div>

        {confirmingClose && open && session ? (
          <div className="card-footer confirm">
            <p>
              {waiting.length === 0
                ? 'Close office hours?'
                : `Close office hours? The ${waiting.length === 1 ? 'student' : `${waiting.length} students`} still waiting will be taken out of line.`}
            </p>
            <button
              ref={keepOpenRef}
              type="button"
              className="btn btn-outline"
              onClick={() => setConfirmingClose(false)}
            >
              Keep open
            </button>
            <button
              type="button"
              className="btn btn-danger"
              disabled={busy !== null}
              onClick={() => {
                setConfirmingClose(false)
                void run('close', async () => {
                  await closeSession(session.id)
                  return 'Office hours are closed.'
                })
              }}
            >
              Close now
            </button>
          </div>
        ) : (
          <div className="card-footer">
            {open && session ? (
              <>
                <button
                  type="button"
                  className="btn btn-outline"
                  onClick={askToClose}
                  disabled={busy !== null}
                >
                  Close office hours
                </button>
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={busy !== null || waiting.length === 0}
                  onClick={() =>
                    run('call', async () => {
                      const entry = await callNext(session.id)
                      return `Called ${who(entry)}.`
                    })
                  }
                >
                  {busy === 'call' ? 'Calling…' : 'Call next'}
                </button>
              </>
            ) : (
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy !== null}
                onClick={() =>
                  run('open', async () => {
                    await openSession(course.id)
                    return 'Office hours are open. Students can join now.'
                  })
                }
              >
                {busy === 'open' ? 'Opening…' : 'Open office hours'}
              </button>
            )}
          </div>
        )}
      </section>

      {called.length > 0 && (
        <section className="card" aria-labelledby={`${ids}-called`}>
          <div className="card-header">
            <span className="card-icon">
              <BellIcon />
            </span>
            <div>
              <h2 id={`${ids}-called`}>Called</h2>
              <p className="card-desc">Mark each student once you’re done with them.</p>
            </div>
          </div>
          <ul className="entries">
            {called.map((entry) => (
              <li key={entry.id} className="entry">
                <div className="entry-main">
                  <p className="entry-name">{who(entry)}</p>
                  <p className="entry-topic">{entry.topic}</p>
                  <p className="entry-meta">
                    {PLACE_LABELS[entry.place]}
                    {entry.called_at && ` · called ${ago(entry.called_at, now)}`}
                  </p>
                </div>
                <div className="entry-actions">
                  <button
                    type="button"
                    className="btn btn-primary btn-small"
                    disabled={busy !== null}
                    aria-label={`Mark ${who(entry)} helped`}
                    onClick={() =>
                      run(`helped-${entry.id}`, async () => {
                        await finishEntry(entry.id, 'helped')
                        return `Marked ${who(entry)} helped.`
                      })
                    }
                  >
                    Helped
                  </button>
                  <button
                    type="button"
                    className="btn btn-outline btn-small"
                    disabled={busy !== null}
                    aria-label={`Mark ${who(entry)} as a no-show`}
                    onClick={() =>
                      run(`no-show-${entry.id}`, async () => {
                        await finishEntry(entry.id, 'no_show')
                        return `Marked ${who(entry)} as a no-show.`
                      })
                    }
                  >
                    No-show
                  </button>
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}

      {open && (
        <section className="card" aria-labelledby={`${ids}-waiting`}>
          <div className="card-header">
            <span className="card-icon">
              <QueueIcon />
            </span>
            <div>
              <h2 id={`${ids}-waiting`}>Waiting</h2>
              <p className="card-desc">First come, first served. Call next takes the top one.</p>
            </div>
          </div>
          {waiting.length === 0 ? (
            <p className="empty">No one is waiting yet. New students appear here by themselves.</p>
          ) : (
            <ol className="entries">
              {waiting.map((entry) => (
                <li key={entry.id} className="entry">
                  <span className="entry-position" aria-hidden="true">
                    {entry.position}
                  </span>
                  <div className="entry-main">
                    <p className="entry-name">{who(entry)}</p>
                    <p className="entry-topic">{entry.topic}</p>
                    <p className="entry-meta">
                      {PLACE_LABELS[entry.place]} · {waitingFor(entry.joined_at, now)}
                    </p>
                  </div>
                </li>
              ))}
            </ol>
          )}
        </section>
      )}
    </div>
  )
}
