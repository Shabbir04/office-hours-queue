import { type FormEvent, useEffect, useId, useRef, useState } from 'react'
import { joinQueue, type Place, PLACE_LABELS, type QueueSpot, TOPIC_MAX_LENGTH } from '../api/queue'

interface JoinFormProps {
  onJoined: (spot: QueueSpot) => void
  /** Move focus to the heading when this screen appears after leaving the queue. */
  focusHeading?: boolean
}

interface FieldErrors {
  place?: string
  topic?: string
}

const PLACES = Object.keys(PLACE_LABELS) as Place[]

export function JoinForm({ onJoined, focusHeading = false }: JoinFormProps) {
  const [place, setPlace] = useState<Place | null>(null)
  const [topic, setTopic] = useState('')
  const [errors, setErrors] = useState<FieldErrors>({})
  const [submitError, setSubmitError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  const headingRef = useRef<HTMLHeadingElement>(null)
  const firstPlaceRef = useRef<HTMLInputElement>(null)
  const topicRef = useRef<HTMLTextAreaElement>(null)
  const ids = useId()

  useEffect(() => {
    if (focusHeading) headingRef.current?.focus()
  }, [focusHeading])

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
      onJoined(await joinQueue({ topic: topic.trim(), place }))
    } catch {
      setSubmitError("Couldn't join the queue. Check your connection and try again.")
      setSubmitting(false)
    }
  }

  const placeErrorId = `${ids}-place-error`
  const topicErrorId = `${ids}-topic-error`
  const topicCountId = `${ids}-topic-count`

  return (
    <section aria-labelledby={`${ids}-heading`}>
      <h2 id={`${ids}-heading`} ref={headingRef} tabIndex={-1}>
        Join the queue
      </h2>

      <form onSubmit={handleSubmit} noValidate>
        <fieldset>
          <legend>Where are you?</legend>
          <div className="choices">
            {PLACES.map((value, index) => (
              <label key={value} className="choice">
                <input
                  ref={index === 0 ? firstPlaceRef : undefined}
                  type="radio"
                  name="place"
                  value={value}
                  checked={place === value}
                  onChange={() => setPlace(value)}
                  aria-describedby={errors.place ? placeErrorId : undefined}
                />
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

        <div className="field">
          <label htmlFor={`${ids}-topic`}>What do you need help with?</label>
          <textarea
            id={`${ids}-topic`}
            ref={topicRef}
            value={topic}
            onChange={(event) => setTopic(event.target.value)}
            maxLength={TOPIC_MAX_LENGTH}
            rows={3}
            placeholder="For example: Lab 4, question 2 on recursion"
            aria-invalid={errors.topic ? true : undefined}
            aria-describedby={errors.topic ? `${topicErrorId} ${topicCountId}` : topicCountId}
          />
          <p id={topicCountId} className="hint">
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

        <button type="submit" className="primary" disabled={submitting}>
          {submitting ? 'Joining…' : 'Join the queue'}
        </button>
      </form>
    </section>
  )
}
