// The whole app, end to end: real browsers, the real API and database, and real
// sign-in emails read from Mailpit. A TA window and a student window stay in sync
// without reloading.

import AxeBuilder from '@axe-core/playwright'
import {
  type APIRequestContext,
  type Browser,
  expect,
  type Locator,
  type Page,
  test,
  type WebSocketRoute,
} from '@playwright/test'

const MAILPIT = process.env.MAILPIT_URL ?? 'http://localhost:8025'

/** A new address each run, so the per-address limit on sign-in links never trips. */
function newAddress(who: string): string {
  return `e2e-${who}-${Date.now()}-${Math.floor(Math.random() * 1e6)}@luc.edu`
}

/** The sign-in link in the newest email to `email`, read from Mailpit's API. */
async function signInLink(request: APIRequestContext, email: string): Promise<string> {
  let link = ''
  await expect
    .poll(
      async () => {
        const search = await request.get(`${MAILPIT}/api/v1/search`, {
          params: { query: `to:"${email}"` },
        })
        const { messages } = (await search.json()) as { messages: { ID: string }[] }
        if (messages.length === 0) return ''
        const message = await request.get(`${MAILPIT}/api/v1/message/${messages[0].ID}`)
        const { Text } = (await message.json()) as { Text: string }
        link = Text.match(/https?:\/\/\S+\/signin#token=[\w-]+/)?.[0] ?? ''
        return link
      },
      { message: `a sign-in email to ${email}`, timeout: 15_000 },
    )
    .not.toBe('')
  return link
}

/** Sign in from the sign-in page the app is showing, the way a person does. */
async function signIn(page: Page, request: APIRequestContext, email: string): Promise<void> {
  await expectNoAccessibilityProblems(page)
  await page.getByLabel('Your luc.edu email').fill(email)
  await page.getByRole('button', { name: 'Email me a sign-in link' }).click()
  await expect(page.getByRole('heading', { name: 'Check your inbox' })).toBeVisible()
  await expectNoAccessibilityProblems(page)
  await page.goto(await signInLink(request, email))
  await expect(page.getByRole('button', { name: 'Sign in' })).toBeVisible()
  await expectNoAccessibilityProblems(page)
  await page.getByRole('button', { name: 'Sign in' }).click()
}

/** No WCAG 2.1 A or AA problems axe can find on the page as it is now. */
async function expectNoAccessibilityProblems(page: Page): Promise<void> {
  const results = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
    .analyze()
  expect(results.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([])
}

/** Press Tab until `target` has focus, as a keyboard user would. */
async function tabTo(page: Page, target: Locator): Promise<void> {
  for (let presses = 0; presses < 15; presses++) {
    if (await target.evaluate((element) => element === document.activeElement)) return
    await page.keyboard.press('Tab')
  }
  await expect(target).toBeFocused()
}

/** An instructor with a new course and office hours open. Returns the join link. */
async function openOfficeHours(browser: Browser, request: APIRequestContext) {
  const ta = await (await browser.newContext()).newPage()
  await ta.goto('/')
  await signIn(ta, request, newAddress('prof'))
  await expect(ta.getByRole('heading', { name: 'Your courses', level: 1 })).toBeVisible()
  await expectNoAccessibilityProblems(ta)
  await ta.getByLabel('Your name').fill('Professor Ada')
  await ta.getByRole('button', { name: 'Save name' }).click()

  await ta.getByLabel('Course code').fill('COMP 330')
  await ta.getByLabel('Course title').fill('Software Engineering')
  await ta.getByLabel('Term').fill('Spring 2027')
  await ta.getByRole('button', { name: 'Create course' }).click()

  await expect(ta.getByRole('img', { name: 'QR code for the COMP 330 join link' })).toBeVisible()
  const joinLink = await ta.getByLabel('Link', { exact: true }).inputValue()
  expect(joinLink).toMatch(/\/join\/[A-Z2-9]{8}$/)
  await expectNoAccessibilityProblems(ta)

  await ta.getByRole('link', { name: 'Back to the queue' }).click()
  await ta.getByRole('button', { name: 'Open office hours' }).click()
  await expect(ta.getByRole('heading', { name: 'Office hours are open' })).toBeVisible()
  await expect(ta.getByText('Live: updates by itself')).toBeVisible()
  return { ta, joinLink }
}

test('a student joins, is called and helped, and both windows stay in sync', async ({
  browser,
  request,
}) => {
  const { ta, joinLink } = await openOfficeHours(browser, request)

  // The student opens the join link, signs in, and lands in the course's queue.
  const me = await (await browser.newContext()).newPage()
  await me.goto(joinLink)
  await signIn(me, request, newAddress('student'))
  await expect(me.getByRole('heading', { name: 'Join the queue' })).toBeVisible()
  await expectNoAccessibilityProblems(me)

  // Joining with the keyboard only: Tab to the choices, arrow to "On Zoom", type, Enter.
  await expect(me.getByRole('heading', { name: 'Software Engineering', level: 1 })).toBeFocused()
  await tabTo(me, me.getByRole('radio', { name: 'In the room' }))
  await me.keyboard.press('ArrowRight')
  await expect(me.getByRole('radio', { name: 'On Zoom' })).toBeChecked()
  await me.keyboard.press('Tab')
  await expect(me.getByLabel('What do you need help with?')).toBeFocused()
  await me.keyboard.type('Lab 4, question 2')
  await me.keyboard.press('Tab')
  await expect(me.getByRole('button', { name: 'Join the queue' })).toBeFocused()
  await me.keyboard.press('Enter')

  await expect(me.getByText("You're number 1 in line")).toBeVisible()
  await expect(me.getByRole('heading', { name: "You're in line" })).toBeFocused()
  await expectNoAccessibilityProblems(me)

  // The TA's window shows the student without a reload.
  const waiting = ta.getByRole('region', { name: 'Waiting' })
  await expect(waiting.getByText('Lab 4, question 2')).toBeVisible()
  await expect(ta.getByText('1 student is waiting.', { exact: false })).toBeVisible()
  await expectNoAccessibilityProblems(ta)

  // Call next: the student's window says it's their turn, without a reload.
  await ta.getByRole('button', { name: 'Call next' }).click()
  await expect(me.getByRole('heading', { name: "It's your turn" })).toBeVisible()
  await expect(me.getByRole('alert')).toContainText('Watch for them on Zoom')
  await expect(me).toHaveTitle(/^Your turn!/)
  await expectNoAccessibilityProblems(me)

  // Helped: both windows move on.
  await ta.getByRole('button', { name: /^Mark .+ helped$/ }).click()
  await expect(me.getByText('Your turn is over. If you need more help, join again.')).toBeVisible()
  await expect(me.getByRole('heading', { name: 'Join the queue' })).toBeVisible()
  await expect(ta.getByRole('region', { name: 'Called' })).toHaveCount(0)
  await expect(waiting.getByText(/No one is waiting yet/)).toBeVisible()

  // The instructor's stats count the visit.
  await ta.getByRole('link', { name: 'Stats' }).click()
  await expect(ta.getByRole('heading', { name: 'Course stats', level: 1 })).toBeFocused()
  await expect(ta.getByRole('row', { name: 'Students helped 1 1' })).toBeVisible()
  await expect(ta.getByRole('row', { name: 'Office hours held 1 1' })).toBeVisible()
  await expect(ta.getByRole('table')).toHaveCount(2)
  await expectNoAccessibilityProblems(ta)
})

test('a page that loses its connection reconnects and catches up', async ({
  browser,
  request,
}) => {
  const { ta, joinLink } = await openOfficeHours(browser, request)
  const me = await (await browser.newContext()).newPage()

  // Pass the student's live connection through Playwright, so the test can cut it
  // and refuse new ones, the way a dropped network does.
  let networkUp = true
  const open: { page: WebSocketRoute; server: WebSocketRoute }[] = []
  await me.routeWebSocket(/\/api\/v1\/courses\/\d+\/live$/, (page) => {
    if (!networkUp) {
      void page.close({ code: 1011, reason: 'network down' })
      return
    }
    open.push({ page, server: page.connectToServer() })
  })

  await me.goto(joinLink)
  await signIn(me, request, newAddress('student'))
  // The radio itself is hidden behind its chip, so click the chip, as a mouse user does.
  await me.getByText('In the room', { exact: true }).click()
  await expect(me.getByRole('radio', { name: 'In the room' })).toBeChecked()
  await me.getByLabel('What do you need help with?').fill('Recursion')
  await me.getByRole('button', { name: 'Join the queue' }).click()
  await expect(me.getByText("You're number 1 in line")).toBeVisible()

  // The network drops: the page says so, and keeps what it last showed.
  networkUp = false
  for (const { page, server } of open.splice(0)) {
    await page.close({ code: 1011, reason: 'network down' })
    await server.close()
  }
  await expect(me.getByText(/Reconnecting/)).toBeVisible()
  await expect(me.getByText("You're number 1 in line")).toBeVisible()
  await expectNoAccessibilityProblems(me)

  // Meanwhile the TA calls them.
  await ta.getByRole('button', { name: 'Call next' }).click()
  await expect(ta.getByRole('region', { name: 'Called' })).toBeVisible()

  // Back online: the page reconnects at once and shows what it missed.
  networkUp = true
  await me.evaluate(() => window.dispatchEvent(new Event('online')))
  await expect(me.getByRole('heading', { name: "It's your turn" })).toBeVisible()
  await expect(me.getByText('Live: updates by itself')).toBeVisible()
})

test('the error screens say what happened', async ({ page, request }) => {
  await page.goto('/no-such-page')
  await signIn(page, request, newAddress('lost'))
  await expect(page.getByRole('heading', { name: 'Page not found', level: 1 })).toBeVisible()
  await expectNoAccessibilityProblems(page)

  // A join link with no course behind it. 2-9 and A-Z without I or O is the code's alphabet.
  await page.goto('/join/ZZZZ2222')
  await expect(page.getByRole('alert')).toHaveText(
    'No course has that join code. Check the link with your instructor.',
  )
  await expectNoAccessibilityProblems(page)

  // The API can't be reached at all.
  await page.route('**/api/v1/me', (route) => route.abort('connectionrefused'))
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Can’t reach the queue', level: 1 })).toBeVisible()
  await expectNoAccessibilityProblems(page)
})
