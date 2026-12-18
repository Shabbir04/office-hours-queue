import type { Connection } from '../api/live'

const TEXT: Record<Connection, string> = {
  connecting: 'Connecting…',
  live: 'Live: updates by itself',
  reconnecting: 'Reconnecting… The queue may be out of date.',
}

/** Says whether the page is keeping itself up to date. Screen readers hear changes. */
export function ConnectionBadge({ connection }: { connection: Connection }) {
  return (
    <p className="connection" data-state={connection} role="status">
      {TEXT[connection]}
    </p>
  )
}
