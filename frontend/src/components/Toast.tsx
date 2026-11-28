import { useEffect } from 'react'
import { useApp } from '../AppContext'

export function Toast() {
  const { state, dispatch } = useApp()
  useEffect(() => {
    if (!state.toast) return
    const timer = window.setTimeout(() => dispatch({ type: 'toast', value: '' }), 4500)
    return () => window.clearTimeout(timer)
  }, [state.toast, dispatch])
  return state.toast ? (
    <div className="toast" role="status" aria-live="polite">
      {state.toast}
      <button type="button" aria-label="Dismiss message" onClick={() => dispatch({ type: 'toast', value: '' })}>
        Dismiss
      </button>
    </div>
  ) : null
}
