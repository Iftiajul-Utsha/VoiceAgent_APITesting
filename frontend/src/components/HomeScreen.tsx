import { useState, type FormEvent } from 'react'
import type { PanelName } from '../AppContext'
import { HeroObject } from './HeroObject'
import { Logo } from './Logo'

export function HomeScreen({
  openPanel,
  openChat,
  lock,
  toast,
}: {
  openPanel: (panel: PanelName, trigger?: HTMLElement | null) => void
  openChat: (message?: string) => void
  lock: () => void
  toast: (message: string) => void
}) {
  const [command, setCommand] = useState('')
  const [menuOpen, setMenuOpen] = useState(false)

  function submit(event: FormEvent) {
    event.preventDefault()
    if (!command.trim()) return
    openChat(command.trim())
    setCommand('')
  }

  const nav = (
    <>
      <button type="button" onClick={(event) => openPanel('chat', event.currentTarget)}>Chat Sessions</button>
      <button type="button" onClick={(event) => openPanel('reports', event.currentTarget)}>Reports</button>
      <button type="button" onClick={(event) => openPanel('memory', event.currentTarget)}>Memory</button>
    </>
  )

  return (
    <>
      <header className="app-header">
        <button className="logo-button" type="button" aria-label="Go home" onClick={() => { window.location.hash = ''; }}>
          <Logo />
        </button>
        <nav className="app-nav" aria-label="Main navigation">
          {nav}
        </nav>
        <div className="header-actions">
          <button type="button" onClick={(event) => openPanel('settings', event.currentTarget)}>Settings</button>
          <button type="button" onClick={lock}>Lock</button>
          <button
            className="mobile-menu-button"
            type="button"
            aria-expanded={menuOpen}
            aria-label="Toggle navigation"
            onClick={() => setMenuOpen((value) => !value)}
          >
            Menu
          </button>
        </div>
        {menuOpen && <nav className="mobile-nav" aria-label="Small screen navigation">{nav}</nav>}
      </header>
      <main className="app-stage">
        <HeroObject state="idle" />
        <p role="status">SerDunkin is online</p>
        <form className="app-command-bar" onSubmit={submit}>
          <label className="sr-only" htmlFor="home-command">Ask SerDunkin</label>
          <input
            id="home-command"
            value={command}
            placeholder="Ask SerDunkin..."
            onChange={(event) => setCommand(event.target.value)}
          />
          <button type="submit" disabled={!command.trim()}>Send</button>
          <button type="button" onClick={() => toast('Voice mode is planned for Phase 2.')}>Mic</button>
        </form>
      </main>
      <footer className="app-footer">Developed with Caffeine &amp; AI - by Iftiajul Utsha</footer>
    </>
  )
}
