import { useId, useState } from 'react'
import { leaveQueue, PLACE_LABELS } from '../api/queue'
import type { Spot } from '../api/types'
import { ago, useNow } from '../time'
import { BellIcon, ClockIcon } from './Icons'

interface MySpotProps {
  spot: Spot
  /** Called after leaving; the screen stays until it finishes. */
  onLeft: () => Promise<void>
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

function SpotDetails({ spot }: { spot: Spot }) {
  return (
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
  )
}

/** Waiting in line: your number, how many are ahead, and a way out. */
export function MySpot({ spot, onLeft }: MySpotProps) {
  const [leaving, setLeaving] = useState(false)
  const [leaveError, setLeaveError] = useState<string | null>(null)
  const now = useNow()
  const ids = useId()
  const headingId = `${ids}-heading`
  const position = spot.position ?? spot.ahead + 1

  async function handleLeave() {
    setLeaving(true)
    setLeaveError(null)
    try {
      await leaveQueue(spot.session_id)
      await onLeft()
    } catch (error) {
      setLeaveError(error instanceof Error ? error.message : "Couldn't leave the queue.")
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
          <h2 id={headingId} tabIndex={-1}>
            You're in line
          </h2>
          <p className="card-desc">
            The TA calls students in the order they joined. You joined {ago(spot.joined_at, now)}.
          </p>
        </div>
      </div>

      <div className="card-body">
        {/* aria-live announces each move up the line. */}
        <div aria-live="polite">
          <p className="position">
            You're number <strong>{position}</strong> in line
          </p>
          <p className="ahead">{aheadText(spot.ahead)}</p>
        </div>

        <QueueStrip position={position} />
        <SpotDetails spot={spot} />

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

/** Called: the TA is ready. role="alert" makes screen readers say it at once. */
export function CalledCard({ spot }: { spot: Spot }) {
  const ids = useId()
  const headingId = `${ids}-heading`
  return (
    <section className="card card-called" aria-labelledby={headingId}>
      <div className="card-header">
        <span className="card-icon card-icon-called">
          <BellIcon />
        </span>
        <div>
          <h2 id={headingId} tabIndex={-1}>
            It's your turn
          </h2>
          <p role="alert" className="called-text">
            {spot.place === 'zoom'
              ? 'A TA has called you. Watch for them on Zoom.'
              : 'A TA has called you. Head to the TA now.'}
          </p>
        </div>
      </div>
      <div className="card-body">
        <SpotDetails spot={spot} />
      </div>
    </section>
  )
}
