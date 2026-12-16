import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { QueueSpot } from '../api/queue'
import { MySpot } from './MySpot'

function spotAt(position: number): QueueSpot {
  return { entryId: 'e1', topic: 'Lab 4', place: 'zoom', position, ahead: position - 1 }
}

function stripBlocks(container: HTMLElement): string[] {
  return [...container.querySelectorAll('.strip-blocks .block')].map((block) => block.textContent ?? '')
}

describe('MySpot', () => {
  it('tells the first student they are next and shows only their own block', () => {
    const { container } = render(<MySpot spot={spotAt(1)} onLeft={() => {}} />)

    expect(screen.getByText("You're next. The TA will call you soon.")).toBeInTheDocument()
    expect(stripBlocks(container)).toEqual(['You'])
  })

  it('uses "person" for one student ahead', () => {
    render(<MySpot spot={spotAt(2)} onLeft={() => {}} />)

    expect(screen.getByText('1 person is ahead of you.')).toBeInTheDocument()
  })

  it('shows the last 9 people ahead and counts the rest in a "+N" block', () => {
    const { container } = render(<MySpot spot={spotAt(25)} onLeft={() => {}} />)

    expect(stripBlocks(container)).toEqual([
      '+15', '16', '17', '18', '19', '20', '21', '22', '23', '24', 'You',
    ])
  })

  it('hides the strip from screen readers, since the text already says the same', () => {
    const { container } = render(<MySpot spot={spotAt(3)} onLeft={() => {}} />)

    expect(container.querySelector('.strip-blocks')?.closest('[aria-hidden="true"]')).not.toBeNull()
  })
})
