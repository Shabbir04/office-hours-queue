import { type FormEvent, useId, useRef, useState } from 'react'
import { joinQueue, type Place, PLACE_LABELS, TOPIC_MAX_LENGTH } from '../api/queue'
import { JoinIcon, RoomIcon, VideoIcon } from './Icons'

interface JoinFormProps {
  sessionId: number
  /** How many students are waiting now. */
  waitingCount: number
  /** Called after joining; the form stays until it finishes, so the screen doesn't flash. */
  onJoined: () => Promise<void>
}

interface FieldErrors {
  place?: string
  topic?: string
}

const PLACES = Object.keys(PLACE_LABELS) as Place[]

function waitingText(count: number): string {
  if (count === 0) return 'No one is waiting. Join now and you’re next.'
  if (count === 1) return '1 student is waiting.'
  return `${count} students are waiting.`
}

export function JoinForm({ sessionId, waitingCount, onJoined }: JoinFormProps) {
  const [place, setPlace] = useState<Place | null>(null)
  const [topic, setTopic] = useState('')
  const [errors, setErrors] = useState<FieldErrors>({})
  const [submitError, setSubmitError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  const firstPlaceRef = useRef<HTMLInputElement>(null)
  const topicRef = useRef<HTMLTextAreaElement>(null)
  const ids = useId()

  function validate(): FieldErrors {
    const found: FieldErrors = {}
    if (place === null) found.place = 'Choose where you are: in the room or on Zoom.'
    if (topic.trim() === '') found.topic = 'Tell the TA what you need help with.'
    return found
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const found = validate()
    setErrors(found)
    setSubmitError(null)

    if (found.place) {
      firstPlaceRef.current?.focus()
      return
    }
    if (found.topic || place === null) {
      topicRef.current?.focus()
      return
    }

    setSubmitting(true)
    try {
      await joinQueue(sessionId, { topic: topic.trim(), place })
      await onJoined()
    } catch (error) {
      setSubmitError(error instanceof Error ? error.message : "Couldn't join the queue.")
      setSubmitting(false)
    }
  }

  const headingId = `${ids}-heading`
  const placeErrorId = `${ids}-place-error`
  const topicErrorId = `${ids}-topic-error`
  const topicCountId = `${ids}-topic-count`

  return (
    <section className="card" aria-labelledby={headingId}>
      <div className="card-header">
        <span className="card-icon">
          <JoinIcon />
        </span>
        <div>
          <h2 id={headingId} tabIndex={-1}>
            Join the queue
          </h2>
          <p className="card-desc">{waitingText(waitingCount)}</p>
        </div>
      </div>

      <form onSubmit={handleSubmit} noValidate>
        <div className="card-body">
          <fieldset>
            <legend className="field-label">Where are you?</legend>
            <div className="chips" data-invalid={errors.place ? true : undefined}>
              {PLACES.map((value, index) => (
                <label key={value} className="chip">
                  <input
                    ref={index === 0 ? firstPlaceRef : undefined}
                    className="sr-only"
                    type="radio"
                    name="place"
                    value={value}
                    checked={place === value}
                    onChange={() => {
                      setPlace(value)
                      setErrors((current) => ({ ...current, place: undefined }))
                    }}
                    aria-describedby={errors.place ? placeErrorId : undefined}
                  />
                  {value === 'zoom' ? <VideoIcon /> : <RoomIcon />}
                  {PLACE_LABELS[value]}
                </label>
              ))}
            </div>
            {errors.place && (
              <p id={placeErrorId} className="field-error">
                {errors.place}
              </p>
            )}
          </fieldset>

          <div>
            <label className="field-label" htmlFor={`${ids}-topic`}>
              What do you need help with?
            </label>
            <textarea
              id={`${ids}-topic`}
              ref={topicRef}
              value={topic}
              onChange={(event) => {
                setTopic(event.target.value)
                // Clear the error once there is real text; spaces alone still count as empty.
                if (event.target.value.trim() !== '') {
                  setErrors((current) => ({ ...current, topic: undefined }))
                }
              }}
              maxLength={TOPIC_MAX_LENGTH}
              rows={3}
              placeholder="For example: Lab 4, question 2 on recursion"
              aria-invalid={errors.topic ? true : undefined}
              aria-describedby={errors.topic ? `${topicErrorId} ${topicCountId}` : topicCountId}
            />
            <p id={topicCountId} className="counter">
              {topic.length}/{TOPIC_MAX_LENGTH} characters
            </p>
            {errors.topic && (
              <p id={topicErrorId} className="field-error">
                {errors.topic}
              </p>
            )}
          </div>

          {submitError && (
            <p role="alert" className="field-error">
              {submitError}
            </p>
          )}
        </div>

        <div className="card-footer">
          <button type="submit" className="btn btn-primary" disabled={submitting}>
            {submitting ? 'Joining…' : 'Join the queue'}
          </button>
        </div>
      </form>
    </section>
  )
}
