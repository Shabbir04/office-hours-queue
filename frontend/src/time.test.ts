import { describe, expect, it } from 'vitest'
import { ago, clockHour, durationSince, hourRange, waitingFor } from './time'

const now = Date.parse('2027-02-01T15:00:00Z')
const before = (minutes: number) => new Date(now - minutes * 60_000).toISOString()

describe('how long ago', () => {
  it.each([
    [0, 'just now'],
    [0.9, 'just now'],
    [1, '1 min'],
    [59, '59 min'],
    [60, '1 h'],
    [65, '1 h 5 min'],
    [-2, 'just now'], // a server clock a little ahead never shows a minus
  ])('%s minutes reads "%s"', (minutes, text) => {
    expect(durationSince(before(minutes), now)).toBe(text)
  })

  it('never says "just now ago"', () => {
    expect(ago(before(0), now)).toBe('just now')
    expect(ago(before(4), now)).toBe('4 min ago')
    expect(waitingFor(before(0), now)).toBe('joined just now')
    expect(waitingFor(before(4), now)).toBe('waiting 4 min')
  })
})

describe('hours of the day', () => {
  it('reads as a clock', () => {
    expect([0, 9, 11, 12, 13, 23].map(clockHour)).toEqual(['12 AM', '9 AM', '11 AM', '12 PM', '1 PM', '11 PM'])
    expect([9, 11, 12, 23].map(hourRange)).toEqual(['9 to 10 AM', '11 AM to 12 PM', '12 to 1 PM', '11 PM to 12 AM'])
  })
})
