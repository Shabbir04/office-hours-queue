import { useState } from 'react'
import type { QueueSpot } from './api/queue'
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
    <div className="page">
      <header className="site-header">
        <h1>Office Hours Queue</h1>
        <p className="course">Demo course</p>
      </header>

      <main>
        <p className="preview-note">Preview with fake data. Not connected to the server yet.</p>
        {spot ? (
          <MySpot spot={spot} onLeft={handleLeft} />
        ) : (
          <JoinForm onJoined={setSpot} focusHeading={hasLeft} />
        )}
      </main>
    </div>
  )
}
