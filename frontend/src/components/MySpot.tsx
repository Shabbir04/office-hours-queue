import { useEffect, useId, useRef, useState } from 'react'
import { leaveQueue, PLACE_LABELS, type QueueSpot } from '../api/queue'

interface MySpotProps {
  spot: QueueSpot
  onLeft: () => void
}

function aheadText(ahead: number): string {
  if (ahead === 0) return "You're next. The TA will call you soon."
  if (ahead === 1) return '1 person is ahead of you.'
  return `${ahead} people are ahead of you.`
}

export function MySpot({ spot, onLeft }: MySpotProps) {
  const [leaving, setLeaving] = useState(false)
  const [leaveError, setLeaveError] = useState<string | null>(null)
  const headingRef = useRef<HTMLHeadingElement>(null)
  const ids = useId()

  // Screen reader and keyboard users land on this screen's heading
  // instead of staying on a button that no longer exists.
  useEffect(() => {
    headingRef.current?.focus()
  }, [])

  async function handleLeave() {
    setLeaving(true)
    setLeaveError(null)
    try {
      await leaveQueue(spot.entryId)
      onLeft()
    } catch {
      setLeaveError("Couldn't leave the queue. Try again.")
      setLeaving(false)
    }
  }

  return (
    <section aria-labelledby={`${ids}-heading`}>
      <h2 id={`${ids}-heading`} ref={headingRef} tabIndex={-1}>
        You're in line
      </h2>

      {/* aria-live announces changes when the queue moves. */}
      <div className="spot" aria-live="polite">
        <p className="position">
          You're number <strong>{spot.position}</strong> in line
        </p>
        <p>{aheadText(spot.ahead)}</p>
      </div>

      <dl className="details">
        <dt>Your topic</dt>
        <dd>{spot.topic}</dd>
        <dt>Where you are</dt>
        <dd>{PLACE_LABELS[spot.place]}</dd>
      </dl>

      {leaveError && (
        <p role="alert" className="field-error">
          {leaveError}
        </p>
      )}

      <button type="button" className="secondary" onClick={handleLeave} disabled={leaving}>
        {leaving ? 'Leaving…' : 'Leave the queue'}
      </button>
    </section>
  )
}
