import { createContext, useContext, useMemo, useReducer, type Dispatch, type ReactNode } from 'react'

export type AppStateName = 'locked' | 'unlocking' | 'unlocked'
export type PanelName = 'chat' | 'reports' | 'memory' | 'settings'

type State = {
  appState: AppStateName
  panel: PanelName | null
  reduceEffects: boolean
  toast: string
}

type Action =
  | { type: 'state'; value: AppStateName }
  | { type: 'panel'; value: PanelName | null }
  | { type: 'reduce-effects'; value: boolean }
  | { type: 'toast'; value: string }

const initialState: State = {
  appState: 'locked',
  panel: null,
  reduceEffects: false,
  toast: '',
}

function reducer(state: State, action: Action): State {
  switch (action.type) {
    case 'state':
      return { ...state, appState: action.value }
    case 'panel':
      return { ...state, panel: action.value }
    case 'reduce-effects':
      return { ...state, reduceEffects: action.value }
    case 'toast':
      return { ...state, toast: action.value }
  }
}

const AppContext = createContext<{ state: State; dispatch: Dispatch<Action> } | null>(null)

export function AppProvider({ children }: { children: ReactNode }) {
  const [state, dispatch] = useReducer(reducer, initialState)
  const value = useMemo(() => ({ state, dispatch }), [state])
  return <AppContext.Provider value={value}>{children}</AppContext.Provider>
}

export function useApp() {
  const context = useContext(AppContext)
  if (!context) throw new Error('useApp must be used inside AppProvider.')
  return context
}
