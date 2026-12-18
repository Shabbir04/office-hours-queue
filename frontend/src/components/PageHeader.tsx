import { type ReactNode, useEffect, useRef } from 'react'

interface PageHeaderProps {
  eyebrow?: ReactNode
  title: string
  /** The browser tab's title. Defaults to the page title. */
  documentTitle?: string
  children?: ReactNode
}

/**
 * Each page's heading. A new page moves focus here, so screen reader users hear where
 * they are and keyboard users start from the top, as with a full page load.
 */
export function PageHeader({ eyebrow, title, documentTitle, children }: PageHeaderProps) {
  const headingRef = useRef<HTMLHeadingElement>(null)

  useEffect(() => {
    headingRef.current?.focus()
  }, [title])

  useEffect(() => {
    document.title = `${documentTitle ?? title} · Office Hours Queue`
  }, [documentTitle, title])

  return (
    <header className="page-header">
      {eyebrow && <p className="eyebrow">{eyebrow}</p>}
      <h1 ref={headingRef} tabIndex={-1}>
        {title}
      </h1>
      {children}
    </header>
  )
}
