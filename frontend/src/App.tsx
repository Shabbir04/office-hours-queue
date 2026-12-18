import { type ReactNode, useCallback, useEffect, useState } from 'react'
import { ApiError, api, SIGNED_OUT_EVENT } from './api/client'
import type { Me } from './api/types'
import { HomeIcon, LogoMark, SignOutIcon } from './components/Icons'
import { PageHeader } from './components/PageHeader'
import { CoursePage } from './pages/CoursePage'
import { HomePage } from './pages/HomePage'
import { JoinCoursePage } from './pages/JoinCoursePage'
import { SetupPage } from './pages/SetupPage'
import { StatsPage } from './pages/StatsPage'
import { AFTER_SIGN_IN_KEY, SignInPage } from './pages/SignInPage'
import { Link } from './components/Link'
import { feedbackUrl } from './feedback'
import { navigate, usePath } from './router'

function Shell({ me, onSignOut, children }: { me: Me | null; onSignOut: () => void; children: ReactNode }) {
  const path = usePath()
  return (
    <div className="shell">
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      {/* Side rail on wide screens, top bar on phones. */}
      <div className="rail">
        <LogoMark />
        {me && (
          <nav aria-label="Main">
            <Link
              className="rail-link"
              to="/"
              aria-current={path === '/' ? 'page' : undefined}
              title="Your courses"
            >
              <HomeIcon />
              <span className="sr-only">Your courses</span>
            </Link>
            <button type="button" className="rail-link" onClick={onSignOut} title="Sign out">
              <SignOutIcon />
              <span className="sr-only">Sign out</span>
            </button>
          </nav>
        )}
      </div>
      <main id="main" className="content" tabIndex={-1}>
        <div className="content-inner">{children}</div>
        <footer className="site-footer">
          Something wrong or missing?{' '}
          <a href={feedbackUrl(path)} target="_blank" rel="noopener noreferrer">
            Send feedback<span className="sr-only"> (opens GitHub in a new tab)</span>
          </a>
        </footer>
      </main>
    </div>
  )
}

function Page({ path, me, onMe }: { path: string; me: Me; onMe: (me: Me) => void }) {
  const join = path.match(/^\/join\/([A-Za-z0-9]{1,16})$/)
  if (join) return <JoinCoursePage code={join[1]} />
  const setup = path.match(/^\/courses\/(\d+)\/setup$/)
  if (setup) return <SetupPage key={setup[1]} courseId={Number(setup[1])} />
  const stats = path.match(/^\/courses\/(\d+)\/stats$/)
  if (stats) return <StatsPage key={stats[1]} courseId={Number(stats[1])} />
  const course = path.match(/^\/courses\/(\d+)$/)
  // The key gives each course its own page state and live connection.
  if (course) return <CoursePage key={course[1]} courseId={Number(course[1])} />
  if (path === '/') return <HomePage me={me} onMe={onMe} />
  return (
    <>
      <PageHeader title="Page not found" />
      <p>
        <Link to="/">See your courses</Link>
      </p>
    </>
  )
}

export default function App() {
  const path = usePath()
  // undefined: still checking; null: signed out.
  const [me, setMe] = useState<Me | null | undefined>(undefined)
  const [problem, setProblem] = useState<string | null>(null)

  const loadMe = useCallback(() => {
    api<Me>('GET', '/me')
      .then(setMe)
      .catch((error: ApiError) => (error.status === 401 ? setMe(null) : setProblem(error.message)))
  }, [])

  useEffect(loadMe, [loadMe])

  function retry() {
    setProblem(null)
    loadMe()
  }

  // Remember the page someone was opening when asked to sign in, such as a join link.
  useEffect(() => {
    if (me === null && path !== '/signin') localStorage.setItem(AFTER_SIGN_IN_KEY, path)
  }, [me, path])

  useEffect(() => {
    const signedOut = () => setMe(null)
    window.addEventListener(SIGNED_OUT_EVENT, signedOut)
    return () => window.removeEventListener(SIGNED_OUT_EVENT, signedOut)
  }, [])

  function handleSignedIn(signedIn: Me) {
    setMe(signedIn)
    const next = localStorage.getItem(AFTER_SIGN_IN_KEY)
    localStorage.removeItem(AFTER_SIGN_IN_KEY)
    navigate(next && next.startsWith('/') && !next.startsWith('//') ? next : '/', { replace: true })
  }

  async function handleSignOut() {
    await api('POST', '/auth/logout').catch(() => {})
    setMe(null)
    navigate('/', { replace: true })
  }

  let page: ReactNode
  if (problem) {
    page = (
      <>
        <PageHeader title="Can’t reach the queue" />
        <p className="field-error alert-box" role="alert">
          {problem}
        </p>
        <p>
          <button type="button" className="btn btn-outline" onClick={retry}>
            Try again
          </button>
        </p>
      </>
    )
  } else if (me === undefined) {
    page = (
      <p className="loading" role="status">
        Loading…
      </p>
    )
  } else if (me === null || path === '/signin') {
    page = <SignInPage onSignedIn={handleSignedIn} />
  } else {
    page = <Page path={path} me={me} onMe={setMe} />
  }

  return (
    <Shell me={me ?? null} onSignOut={handleSignOut}>
      {page}
    </Shell>
  )
}
