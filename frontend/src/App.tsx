import { useState } from 'react'
import type { QueueSpot } from './api/queue'
import { LogoMark, QueueIcon } from './components/Icons'
import { JoinForm } from './components/JoinForm'
import { MySpot } from './components/MySpot'

export default function App() {
  const [spot, setSpot] = useState<QueueSpot | null>(null)
  const [hasLeft, setHasLeft] = useState(false)

  function handleLeft() {
    setSpot(null)
    setHasLeft(true)
  }

  return (
    <div className="shell">
      {/* Side rail on wide screens, top bar on phones. */}
      <div className="rail">
        <LogoMark />
        <nav aria-label="Main">
          <a className="rail-link" href="/" aria-current="page" title="Queue">
            <QueueIcon />
            <span className="sr-only">Queue</span>
          </a>
        </nav>
      </div>

      <div className="content">
        <div className="content-inner">
          <header className="page-header">
            <p className="eyebrow">Demo course</p>
            <h1>Office Hours Queue</h1>
            <p className="preview-badge">Preview with fake data. Not connected to the server yet.</p>
          </header>

          <main>
            {spot ? (
              <MySpot spot={spot} onLeft={handleLeft} />
            ) : (
              <JoinForm onJoined={setSpot} focusHeading={hasLeft} />
            )}
          </main>
        </div>
      </div>
    </div>
  )
}
