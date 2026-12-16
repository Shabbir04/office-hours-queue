import { useEffect, useId, useRef, useState } from 'react'
import { leaveQueue, PLACE_LABELS, type QueueSpot } from '../api/queue'
import { ClockIcon } from './Icons'

interface MySpotProps {
  spot: QueueSpot
  onLeft: () => void
}

// The strip shows at most this many people ahead; the rest become "+N".
const MAX_BLOCKS_AHEAD = 9

function aheadText(ahead: number): string {
  if (ahead === 0) return "You're next. The TA will call you soon."
  if (ahead === 1) return '1 person is ahead of you.'
  return `${ahead} people are ahead of you.`
}

/** A row of blocks, one per person ahead, then "You". Screen readers skip it: the text says the same. */
function QueueStrip({ position }: { position: number }) {
  const ahead = position - 1
  const hidden = Math.max(0, ahead - MAX_BLOCKS_AHEAD)
  const shown = Array.from({ length: ahead - hidden }, (_, i) => hidden + i + 1)

  return (
    <div aria-hidden="true">
      <p className="strip-label">Front of the line</p>
      <div className="strip-blocks">
        {hidden > 0 && <span className="block block-more">+{hidden}</span>}
        {shown.map((number) => (
          <span key={number} className="block">
            {number}
          </span>
        ))}
        <span className="block block-you">You</span>
      </div>
    </div>
  )
}

export function MySpot({ spot, onLeft }: MySpotProps) {
  const [leaving, setLeaving] = useState(false)
  const [leaveError, setLeaveError] = useState<string | null>(null)
  const headingRef = useRef<HTMLHeadingElement>(null)
  const ids = useId()
  const headingId = `${ids}-heading`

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
    <section className="card" aria-labelledby={headingId}>
      <div className="card-header">
        <span className="card-icon">
          <ClockIcon />
        </span>
        <div>
          <h2 id={headingId} ref={headingRef} tabIndex={-1}>
            You're in line
          </h2>
          <p className="card-desc">The TA calls students in the order they joined.</p>
        </div>
      </div>

      <div className="card-body">
        {/* aria-live announces changes when the queue moves. */}
        <div aria-live="polite">
          <p className="position">
            You're number <strong>{spot.position}</strong> in line
          </p>
          <p className="ahead">{aheadText(spot.ahead)}</p>
        </div>

        <QueueStrip position={spot.position} />

        <dl className="details">
          <div className="detail-row">
            <dt>Your topic</dt>
            <dd>{spot.topic}</dd>
          </div>
          <div className="detail-row">
            <dt>Where you are</dt>
            <dd>{PLACE_LABELS[spot.place]}</dd>
          </div>
        </dl>

        {leaveError && (
          <p role="alert" className="field-error">
            {leaveError}
          </p>
        )}
      </div>

      <div className="card-footer">
        <button type="button" className="btn btn-outline" onClick={handleLeave} disabled={leaving}>
          {leaving ? 'Leaving…' : 'Leave the queue'}
        </button>
      </div>
    </section>
  )
}
