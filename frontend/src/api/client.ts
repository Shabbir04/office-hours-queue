// Calls the FastAPI back end. The page and the API share one address (nginx in Docker,
// the Vite proxy in development), so the session cookie goes along by itself.

export const API_PREFIX = '/api/v1'

/** Sent on window when the server says the person isn't signed in. App shows sign-in. */
export const SIGNED_OUT_EVENT = 'ohq:signed-out'

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

type Method = 'GET' | 'POST' | 'PATCH' | 'DELETE'

export async function api<T>(method: Method, path: string, body?: unknown): Promise<T> {
  let response: Response
  try {
    response = await fetch(API_PREFIX + path, {
      method,
      credentials: 'same-origin',
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    throw new ApiError(0, "Couldn't reach the server. Check your connection and try again.")
  }

  if (response.status === 401) window.dispatchEvent(new Event(SIGNED_OUT_EVENT))
  if (response.status === 204) return undefined as T
  const data: unknown = await response.json().catch(() => null)
  if (!response.ok) throw new ApiError(response.status, errorMessage(response.status, data))
  return data as T
}

/** The server's own words when it sent some, written for people. */
function errorMessage(status: number, data: unknown): string {
  const detail = (data as { detail?: unknown } | null)?.detail
  if (typeof detail === 'string') return detail
  // FastAPI's 422 answer lists what was wrong with each field.
  if (Array.isArray(detail) && typeof detail[0]?.msg === 'string') {
    return detail[0].msg.replace(/^Value error, /, '')
  }
  if (status >= 500) return 'Something went wrong on the server. Try again in a moment.'
  return "That didn't work. Try again."
}
