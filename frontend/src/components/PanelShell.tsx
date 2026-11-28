import { useEffect, useRef, type MutableRefObject, type ReactNode } from 'react'

export function PanelShell({
  title,
  sidebar,
  children,
  onClose,
  trigger,
}: {
  title: string
  sidebar?: ReactNode
  children: ReactNode
  onClose: () => void
  trigger: MutableRefObject<HTMLElement | null>
}) {
  const dialogRef = useRef<HTMLElement>(null)
  const closeRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    const previouslyFocused = document.activeElement as HTMLElement | null
    closeRef.current?.focus()
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        event.preventDefault()
        onClose()
      }
      if (event.key !== 'Tab' || !dialogRef.current) return
      const focusable = Array.from(
        dialogRef.current.querySelectorAll<HTMLElement>(
          'button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])',
        ),
      )
      if (!focusable.length) return
      const first = focusable[0]
      const last = focusable[focusable.length - 1]
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault()
        first.focus()
      }
    }
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('keydown', onKeyDown)
      const target = trigger.current || previouslyFocused
      target?.focus?.()
    }
  }, [onClose, trigger])

  return (
    <section
      aria-label={title}
      aria-modal="true"
      className="panel"
      data-open-panel={title.toLowerCase()}
      ref={dialogRef}
      role="dialog"
    >
      <div className="panel-titlebar">
        <h2>{title}</h2>
        <button ref={closeRef} type="button" onClick={onClose}>Close</button>
      </div>
      <div className="panel-body">
        {sidebar && <aside className="panel-sidebar">{sidebar}</aside>}
        <div className="panel-content">{children}</div>
      </div>
    </section>
  )
}
