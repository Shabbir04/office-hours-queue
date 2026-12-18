// Adds matchers such as toBeInTheDocument() and toHaveFocus() to expect().
import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, expect, vi } from 'vitest'
import { unexpectedRequests } from './fakes'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.useRealTimers()
  localStorage.clear()
  window.history.replaceState(null, '', '/')
  // A request no route answered means the test missed something the page did.
  const unexpected = unexpectedRequests.splice(0)
  expect(unexpected, 'requests the test had no answer for').toEqual([])
})
