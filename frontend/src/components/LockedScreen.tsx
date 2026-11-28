import { useEffect, useRef, useState, type FormEvent } from 'react'
import { ApiError, api } from '../api'
import { HeroObject } from './HeroObject'
import { Logo } from './Logo'

export function LockedScreen({ onUnlock }: { onUnlock: () => void }) {
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [attempts, setAttempts] = useState(0)
  const [countdown, setCountdown] = useState(0)
  const inputRef = useRef<HTMLInputElement>(null)
  useEffect(() => {
    inputRef.current?.focus()
  }, [])

  useEffect(() => {
    if (!countdown) return
    const timer = window.setTimeout(() => {
      if (countdown <= 1) {
        setCountdown(0)
        setAttempts(0)
      } else {
        setCountdown(countdown - 1)
      }
    }, 1000)
    return () => window.clearTimeout(timer)
  }, [countdown])

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (countdown) return
    setError('')
    try {
      await api.login(password)
      setPassword('')
      setAttempts(0)
      onUnlock()
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 429) {
        const seconds = Math.max(reason.retryAfter, 30)
        setCountdown(seconds)
        setError(reason.message)
      } else {
        const count = attempts + 1
        setAttempts(count)
        setError(reason instanceof Error ? reason.message : 'Could not unlock.')
        if (count >= 5) setCountdown(30)
      }
    }
  }

  return (
    <main className="locked-screen">
      <header className="locked-header"><Logo /></header>
      <section className="locked-center" aria-labelledby="locked-heading">
        <HeroObject state="idle" locked />
        <h1 id="locked-heading">Welcome to Ser Dunkin&apos;s Playground</h1>
        <p>Halt! Entry Restricted</p>
        <form onSubmit={submit}>
          <label htmlFor="entry-password">Speak the Words</label>
          <input
            ref={inputRef}
            id="entry-password"
            type="password"
            autoComplete="current-password"
            value={password}
            disabled={countdown > 0}
            onChange={(event) => setPassword(event.target.value)}
          />
          <button type="submit" disabled={!password || countdown > 0}>
            {countdown ? `Try again in ${countdown}s` : 'Enter'}
          </button>
        </form>
        {error && <p className="login-error" role="alert">{error}</p>}
        <p aria-live="polite">{attempts} failed {attempts === 1 ? 'attempt' : 'attempts'}</p>
        {countdown > 0 && <p role="status">Entry locked for {countdown} seconds.</p>}
      </section>
    </main>
  )
}
