// The feedback link opens a GitHub issue form (.github/ISSUE_TEMPLATE/feedback.yml),
// with the page filled in. Set VITE_FEEDBACK_URL at build time to send it elsewhere.

const ISSUE_FORM = 'https://github.com/Shabbir04/office-hours-queue/issues/new'

/** The page, safe to put in a public issue: a join link's code would let anyone join. */
export function pageForFeedback(path: string): string {
  return path.replace(/^\/join\/[^/]+/, '/join/(code hidden)')
}

export function feedbackUrl(path: string, base: string = import.meta.env.VITE_FEEDBACK_URL || ISSUE_FORM): string {
  const url = new URL(base)
  if (base === ISSUE_FORM) {
    url.searchParams.set('template', 'feedback.yml')
    url.searchParams.set('page', pageForFeedback(path))
  }
  return url.toString()
}
