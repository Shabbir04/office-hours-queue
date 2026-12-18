import { useEffect, useRef, useState } from 'react'
import type { CourseState } from '../api/types'
import { ClockIcon } from './Icons'
import { JoinForm } from './JoinForm'
import { CalledCard, MySpot } from './MySpot'
import { type StudentView, studentView } from './studentView'

// What to say when the screen changes, so nobody is left wondering where their spot went.
const NOTICES: Partial<Record<`${StudentView}>${StudentView}`, string>> = {
  'called>join': 'Your turn is over. If you need more help, join again.',
  'called>closed': 'Your turn is over.',
  'waiting>join': 'You left the queue.',
  'waiting>closed': 'Office hours closed before a TA could call you.',
}

interface StudentQueueProps {
  state: CourseState
  refresh: () => Promise<void>
}

/** The student's screen: closed, the join form, their spot, or "It's your turn". */
export function StudentQueue({ state, refresh }: StudentQueueProps) {
  const view = studentView(state)
  const [notice, setNotice] = useState<string | null>(null)
  const container = useRef<HTMLDivElement>(null)
  const previous = useRef<StudentView | null>(null)

  // When the screen changes (not on the first load), move focus to the new card's
  // heading, so keyboard and screen reader users aren't left on a button that's gone.
  useEffect(() => {
    const before = previous.current
    previous.current = view
    if (before === null || before === view) return
    setNotice(NOTICES[`${before}>${view}`] ?? null)
    container.current?.querySelector<HTMLElement>('h2')?.focus()
  }, [view])

  return (
    <div ref={container} className="stack">
      {/* Always in the page, so screen readers watch it; empty, it takes no space. */}
      <p role="status" className="notice">
        {notice}
      </p>

      {view === 'called' && state.spot && <CalledCard spot={state.spot} />}
      {view === 'waiting' && state.spot && <MySpot spot={state.spot} onLeft={refresh} />}
      {view === 'join' && state.session && (
        <JoinForm
          sessionId={state.session.id}
          waitingCount={state.waiting_count}
          onJoined={refresh}
        />
      )}
      {view === 'closed' && (
        <section className="card" aria-labelledby="closed-heading">
          <div className="card-header">
            <span className="card-icon">
              <ClockIcon />
            </span>
            <div>
              <h2 id="closed-heading" tabIndex={-1}>
                Office hours are closed
              </h2>
              <p className="card-desc">
                Keep this page open: it changes by itself when a TA opens office hours.
              </p>
            </div>
          </div>
        </section>
      )}
    </div>
  )
}
