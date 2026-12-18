import { useEffect, useState } from 'react'

/** The current time, updated every `everyMs`, so "waited 3 min" keeps counting. */
export function useNow(everyMs = 30_000): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), everyMs)
    return () => clearInterval(timer)
  }, [everyMs])
  return now
}

/** "just now", "4 min", "1 h 5 min". A server clock a little ahead never shows a minus. */
export function durationSince(iso: string, now: number): string {
  const minutes = Math.max(0, Math.floor((now - Date.parse(iso)) / 60_000))
  if (minutes < 1) return 'just now'
  if (minutes < 60) return `${minutes} min`
  const hours = Math.floor(minutes / 60)
  const rest = minutes % 60
  return rest === 0 ? `${hours} h` : `${hours} h ${rest} min`
}

/** "just now" or "4 min ago". */
export function ago(iso: string, now: number): string {
  const duration = durationSince(iso, now)
  return duration === 'just now' ? duration : `${duration} ago`
}

/** "joined just now" or "waiting 4 min", for someone in line. */
export function waitingFor(iso: string, now: number): string {
  const duration = durationSince(iso, now)
  return duration === 'just now' ? 'joined just now' : `waiting ${duration}`
}

/** "2:05 PM", in the person's own time zone and style. */
export function clockTime(iso: string): string {
  return new Date(iso).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
}

/** 9 → "9 AM", 13 → "1 PM", 0 → "12 AM". */
export function clockHour(hour: number): string {
  const suffix = hour < 12 ? 'AM' : 'PM'
  return `${hour % 12 === 0 ? 12 : hour % 12} ${suffix}`
}

/** 9 → "9 to 10 AM", 11 → "11 AM to 12 PM". */
export function hourRange(hour: number): string {
  const start = clockHour(hour)
  const end = clockHour((hour + 1) % 24)
  return start.slice(-2) === end.slice(-2) ? `${start.slice(0, -3)} to ${end}` : `${start} to ${end}`
}
