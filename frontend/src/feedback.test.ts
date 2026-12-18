import { describe, expect, it } from 'vitest'
import { feedbackUrl, pageForFeedback } from './feedback'

describe('the feedback link', () => {
  it('opens the issue form with the page filled in', () => {
    const url = new URL(feedbackUrl('/courses/3'))
    expect(url.origin + url.pathname).toBe('https://github.com/Shabbir04/office-hours-queue/issues/new')
    expect(url.searchParams.get('template')).toBe('feedback.yml')
    expect(url.searchParams.get('page')).toBe('/courses/3')
  })

  it("never puts a course's join code in a public issue", () => {
    expect(pageForFeedback('/join/AB12CD')).toBe('/join/(code hidden)')
    expect(feedbackUrl('/join/AB12CD')).not.toContain('AB12CD')
  })

  it('can point somewhere else, such as a form, without adding anything to it', () => {
    expect(feedbackUrl('/courses/3', 'https://forms.example/abc')).toBe('https://forms.example/abc')
  })
})
