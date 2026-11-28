import { useCallback, useEffect, useRef, useState } from 'react'
import type { PanelName } from './AppContext'
import { useApp } from './AppContext'
import { api } from './api'
import { ChatPanel } from './components/ChatPanel'
import { HomeScreen } from './components/HomeScreen'
import { LockedScreen } from './components/LockedScreen'
import { MemoryPanel } from './components/MemoryPanel'
import { PanelShell } from './components/PanelShell'
import { ReportsPanel } from './components/ReportsPanel'
import { SettingsPanel } from './components/SettingsPanel'
import { Toast } from './components/Toast'

const panels: PanelName[] = ['chat', 'reports', 'memory', 'settings']

function panelFromHash(): PanelName | null {
  const route = window.location.hash.replace(/^#\/?/, '').split('/')[0]
  return panels.includes(route as PanelName) ? (route as PanelName) : null
}

export default function App() {
  const { state, dispatch } = useApp()
  const [initialPrompt, setInitialPrompt] = useState('')
  const [paletteOpen, setPaletteOpen] = useState(false)
  const [authenticated, setAuthenticated] = useState(false)
  const [autoLockMinutes, setAutoLockMinutes] = useState(15)
  const triggerRef = useRef<HTMLElement | null>(null)
  const { appState, panel } = state

  const showToast = useCallback((message: string) => {
    dispatch({ type: 'toast', value: message })
  }, [dispatch])

  const setPanelFromLocation = useCallback(() => {
    dispatch({ type: 'panel', value: panelFromHash() })
  }, [dispatch])

  useEffect(() => {
    let active = true
    api.authStatus().then(({ authenticated: ok }) => {
      if (!active) return
      setAuthenticated(ok)
      dispatch({ type: 'state', value: ok ? 'unlocked' : 'locked' })
      if (ok) {
        setPanelFromLocation()
        api.settings().then((settings) => {
          if (!active) return
          setAutoLockMinutes(settings.auto_lock_minutes)
          dispatch({ type: 'reduce-effects', value: settings.reduce_effects })
        }).catch((error) => showToast(error.message))
      }
    }).catch((error) => {
      if (active) showToast(error.message)
    })
    return () => { active = false }
  }, [dispatch, setPanelFromLocation, showToast])

  useEffect(() => {
    window.addEventListener('hashchange', setPanelFromLocation)
    return () => window.removeEventListener('hashchange', setPanelFromLocation)
  }, [setPanelFromLocation])

  useEffect(() => {
    function unauthorized() {
      setAuthenticated(false)
      dispatch({ type: 'state', value: 'locked' })
      dispatch({ type: 'panel', value: null })
    }
    window.addEventListener('serdunkin:unauthorized', unauthorized)
    return () => window.removeEventListener('serdunkin:unauthorized', unauthorized)
  }, [dispatch])

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k' && appState === 'unlocked') {
        event.preventDefault()
        setPaletteOpen((value) => !value)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [appState])

  useEffect(() => {
    if (!authenticated || appState !== 'unlocked' || autoLockMinutes === 0) return
    let timer = 0
    const reset = () => {
      window.clearTimeout(timer)
      timer = window.setTimeout(async () => {
        try {
          await api.logout()
        } finally {
          setAuthenticated(false)
          dispatch({ type: 'state', value: 'locked' })
          dispatch({ type: 'panel', value: null })
        }
      }, autoLockMinutes * 60_000)
    }
    const events = ['pointerdown', 'keydown', 'mousemove', 'touchstart']
    events.forEach((name) => window.addEventListener(name, reset, { passive: true }))
    reset()
    return () => {
      window.clearTimeout(timer)
      events.forEach((name) => window.removeEventListener(name, reset))
    }
  }, [authenticated, appState, autoLockMinutes, dispatch])

  const openPanel = useCallback((nextPanel: PanelName, trigger?: HTMLElement | null) => {
    triggerRef.current = trigger || document.activeElement as HTMLElement
    if (window.location.hash === `#${nextPanel}`) {
      dispatch({ type: 'panel', value: nextPanel })
    } else {
      window.location.hash = nextPanel
    }
  }, [dispatch])

  const closePanel = useCallback(() => {
    dispatch({ type: 'panel', value: null })
    if (window.location.hash) history.pushState(null, '', `${location.pathname}${location.search}`)
    triggerRef.current?.focus()
  }, [dispatch])

  const unlock = useCallback(() => {
    setAuthenticated(true)
    dispatch({ type: 'state', value: 'unlocking' })
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    window.setTimeout(() => {
      dispatch({ type: 'state', value: 'unlocked' })
      setPanelFromLocation()
      api.settings().then((settings) => {
        setAutoLockMinutes(settings.auto_lock_minutes)
        dispatch({ type: 'reduce-effects', value: settings.reduce_effects })
      }).catch((error) => showToast(error.message))
    }, reduced ? 0 : 800)
  }, [dispatch, setPanelFromLocation, showToast])

  const lock = useCallback(async () => {
    try {
      await api.logout()
    } catch (error) {
      showToast(error instanceof Error ? error.message : 'Could not lock.')
    }
    setAuthenticated(false)
    dispatch({ type: 'state', value: 'locked' })
    dispatch({ type: 'panel', value: null })
    history.pushState(null, '', `${location.pathname}${location.search}`)
  }, [dispatch, showToast])

  function openChat(message = '') {
    setInitialPrompt(message)
    openPanel('chat', document.activeElement as HTMLElement)
  }

  return (
    <div
      className="app-root"
      data-app-state={appState}
      data-open-panel={panel || 'none'}
      data-reduce-effects={state.reduceEffects}
    >
      <div hidden={appState === 'unlocked'} aria-hidden={appState === 'unlocked'}>
        <LockedScreen onUnlock={unlock} />
      </div>
      <div hidden={appState !== 'unlocked'} aria-hidden={appState !== 'unlocked'}>
        <HomeScreen
          openPanel={openPanel}
          openChat={openChat}
          lock={lock}
          toast={showToast}
        />
        {panel && (
          <PanelShell
            title={{ chat: 'Chat Sessions', reports: 'Reports', memory: 'Memory', settings: 'Settings' }[panel]}
            onClose={closePanel}
            trigger={triggerRef}
          >
            {panel === 'chat' && (
              <ChatPanel
                initialPrompt={initialPrompt}
                clearInitialPrompt={() => setInitialPrompt('')}
                toast={showToast}
              />
            )}
            {panel === 'reports' && <ReportsPanel toast={showToast} />}
            {panel === 'memory' && <MemoryPanel toast={showToast} />}
            {panel === 'settings' && (
              <SettingsPanel
                toast={showToast}
                onReduceEffects={(value) => dispatch({ type: 'reduce-effects', value })}
                onAutoLockChange={setAutoLockMinutes}
              />
            )}
          </PanelShell>
        )}
      </div>
      {paletteOpen && appState === 'unlocked' && (
        <div
          className="palette-backdrop"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) setPaletteOpen(false)
          }}
        >
          <section className="command-palette" role="dialog" aria-modal="true" aria-label="Command palette">
            <h2>Go to</h2>
            {panels.map((item) => (
              <button key={item} type="button" onClick={(event) => {
                setPaletteOpen(false)
                openPanel(item, event.currentTarget)
              }}>{item[0].toUpperCase() + item.slice(1)}</button>
            ))}
            <button type="button" onClick={() => { setPaletteOpen(false); void lock() }}>Lock SerDunkin</button>
            <button type="button" onClick={() => setPaletteOpen(false)}>Close</button>
          </section>
        </div>
      )}
      <Toast />
    </div>
  )
}
