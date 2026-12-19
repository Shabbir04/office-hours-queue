import { type FormEvent, useEffect, useId, useRef, useState } from 'react'
import { api } from '../api/client'
import type { Me } from '../api/types'
import { MailIcon } from '../components/Icons'
import { PageHeader } from '../components/PageHeader'

/** Where to go after signing in. Kept in localStorage, because the link in the email
 * often opens in a new tab. */
export const AFTER_SIGN_IN_KEY = 'ohq:after-sign-in'

function tokenFromHash(): string | null {
  return new URLSearchParams(window.location.hash.slice(1)).get('token')
}

interface SignInPageProps {
  onSignedIn: (me: Me) => void
}

/** Ask for a sign-in link, or, opened from the email, finish signing in. */
export function SignInPage({ onSignedIn }: SignInPageProps) {
  const [token, setToken] = useState(tokenFromHash)

  function askForANewLink() {
    // Drop the used token from the address bar, so a reload doesn't try it again.
    window.history.replaceState(null, '', window.location.pathname)
    setToken(null)
  }

  return token ? (
    <FinishSignIn token={token} onSignedIn={onSignedIn} onAskForANewLink={askForANewLink} />
  ) : (
    <AskForLink />
  )
}

function AskForLink() {
  const [email, setEmail] = useState('')
  const [sentTo, setSentTo] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [sending, setSending] = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)
  const sentHeadingRef = useRef<HTMLHeadingElement>(null)
  const ids = useId()

  useEffect(() => {
    if (sentTo) sentHeadingRef.current?.focus()
  }, [sentTo])

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const address = email.trim().toLowerCase()
    if (!/^[^\s@]+@luc\.edu$/.test(address)) {
      setError('Use your luc.edu email address, like name@luc.edu.')
      inputRef.current?.focus()
      return
    }
    setError(null)
    setSending(true)
    try {
      await api('POST', '/auth/magic-link', { email: address })
      setSentTo(address)
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Couldn’t send the link.')
      inputRef.current?.focus()
    } finally {
      setSending(false)
    }
  }

  return (
    <>
      <PageHeader eyebrow="Office Hours Queue" title="Sign in" />
      {sentTo ? (
        <section className="card" aria-labelledby={`${ids}-sent`}>
          <div className="card-header">
            <span className="card-icon">
              <MailIcon />
            </span>
            <div>
              <h2 id={`${ids}-sent`} ref={sentHeadingRef} tabIndex={-1}>
                Check your inbox
              </h2>
              <p className="card-desc">
                We sent a sign-in link to <strong>{sentTo}</strong>. It works once, for the next 15
                minutes. If it isn’t there, check Junk.
              </p>
            </div>
          </div>
          <div className="card-body">
            <p>
              Open the link in this browser: it signs you in only where you open it. If your email
              opens links somewhere else, such as another browser or your phone, copy the link into
              this browser’s address bar.
            </p>
          </div>
          <div className="card-footer">
            <button
              type="button"
              className="btn btn-outline"
              onClick={() => {
                setSentTo(null)
                requestAnimationFrame(() => inputRef.current?.focus())
              }}
            >
              Use a different email
            </button>
          </div>
        </section>
      ) : (
        <section className="card" aria-labelledby={`${ids}-heading`}>
          <div className="card-header">
            <span className="card-icon">
              <MailIcon />
            </span>
            <div>
              <h2 id={`${ids}-heading`}>Get a sign-in link</h2>
              <p className="card-desc">No password: we email you a link that signs you in.</p>
            </div>
          </div>
          <form onSubmit={handleSubmit} noValidate>
            <div className="card-body">
              <div>
                <label className="field-label" htmlFor={`${ids}-email`}>
                  Your luc.edu email
                </label>
                <input
                  id={`${ids}-email`}
                  ref={inputRef}
                  className="input"
                  type="email"
                  autoComplete="email"
                  inputMode="email"
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                  placeholder="name@luc.edu"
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
              <button type="submit" className="btn btn-primary" disabled={sending}>
                {sending ? 'Sending…' : 'Email me a sign-in link'}
              </button>
            </div>
          </form>
        </section>
      )}
    </>
  )
}

/** Opened from the email. A button, not an automatic sign-in: mail scanners open every
 * link in an email, and would use up the one-time link before the student could. */
function FinishSignIn({
  token,
  onSignedIn,
  onAskForANewLink,
}: {
  token: string
  onSignedIn: (me: Me) => void
  onAskForANewLink: () => void
}) {
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const ids = useId()

  async function finish() {
    setBusy(true)
    setError(null)
    try {
      onSignedIn(await api<Me>('POST', '/auth/verify', { token }))
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Couldn’t sign you in.')
      setBusy(false)
    }
  }

  return (
    <>
      <PageHeader eyebrow="Office Hours Queue" title="Finish signing in" />
      <section className="card" aria-labelledby={`${ids}-heading`}>
        <div className="card-header">
          <span className="card-icon">
            <MailIcon />
          </span>
          <div>
            <h2 id={`${ids}-heading`}>{error ? 'That link didn’t work' : 'You’re almost in'}</h2>
            <p className="card-desc">
              {error ? 'Ask for a new link below.' : 'Press Sign in to sign in on this browser. The link works once.'}
            </p>
          </div>
        </div>
        {error && (
          <div className="card-body">
            <p className="field-error" role="alert">
              {error}
            </p>
          </div>
        )}
        <div className="card-footer">
          {error ? (
            <button type="button" className="btn btn-primary" onClick={onAskForANewLink}>
              Get a new sign-in link
            </button>
          ) : (
            <button type="button" className="btn btn-primary" onClick={finish} disabled={busy}>
              {busy ? 'Signing in…' : 'Sign in'}
            </button>
          )}
        </div>
      </section>
    </>
  )
}
