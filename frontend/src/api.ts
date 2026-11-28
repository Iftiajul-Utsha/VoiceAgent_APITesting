export type AppPanel = 'chat' | 'reports' | 'memory' | 'settings'

export type ChatMessage = {
  id: string
  session_id: string
  role: 'user' | 'assistant'
  content: string
  source: 'text' | 'voice'
  first_token_ms: number | null
  total_ms: number | null
  truncated: number
  created_at: string
}

export type ChatSession = {
  id: string
  title: string
  summary: string
  created_at: string
  updated_at: string
  message_count?: number
}

export type Memory = {
  id: string
  text: string
  category: 'profile' | 'preferences' | 'projects' | 'other'
  pinned: number | boolean
  source: 'manual' | 'auto'
  status: 'active' | 'pending'
  created_at: string
  updated_at: string
}

export type Settings = {
  persona: string
  thinking_default: boolean
  auto_speak: boolean
  auto_suggest_memories: boolean
  auto_summarize: boolean
  auto_lock_minutes: number
  elevenlabs_voice_id: string
  elevenlabs_allowance_chars: number
  reduce_effects: boolean
}

export class ApiError extends Error {
  status: number
  retryAfter: number

  constructor(message: string, status: number, retryAfter = 0) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.retryAfter = retryAfter
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(path, {
    ...init,
    credentials: 'same-origin',
    headers: {
      ...(init.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
      ...init.headers,
    },
  })
  if (!response.ok) {
    if (
      response.status === 401 &&
      path !== '/api/auth/login' &&
      path !== '/api/auth/status'
    ) {
      window.dispatchEvent(new Event('serdunkin:unauthorized'))
    }
    let message = `Request failed (${response.status}).`
    try {
      const body = await response.json()
      message = body.detail || body.message || message
    } catch {
      // Keep the HTTP status message when the server does not return JSON.
    }
    throw new ApiError(
      message,
      response.status,
      Number(response.headers.get('Retry-After') || 0),
    )
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

function json(body: unknown): RequestInit {
  return { method: 'POST', body: JSON.stringify(body) }
}

export const api = {
  authStatus: () => request<{ authenticated: boolean }>('/api/auth/status'),
  login: (password: string) =>
    request<{ ok: boolean }>('/api/auth/login', json({ password })),
  logout: () => request<{ ok: boolean }>('/api/auth/logout', json({})),
  changePassword: (current: string, next: string) =>
    request<{ ok: boolean }>('/api/auth/change-password', json({ current, new: next })),
  sessions: () => request<ChatSession[]>('/api/sessions'),
  createSession: (title = 'New chat') =>
    request<ChatSession>('/api/sessions', json({ title })),
  renameSession: (id: string, title: string) =>
    request<ChatSession>(`/api/sessions/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify({ title }),
    }),
  deleteSession: (id: string) =>
    request<{ ok: boolean }>(`/api/sessions/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  messages: (id: string) =>
    request<ChatMessage[]>(`/api/sessions/${encodeURIComponent(id)}/messages`),
  chat: async (
    payload: {
      session_id: string | null
      message: string
      memory_enabled: boolean
      thinking: boolean
    },
    signal: AbortSignal,
    onEvent: (event: string, data: Record<string, unknown>) => void,
  ) => {
    const response = await fetch('/api/chat', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      signal,
    })
    if (!response.ok) {
      if (response.status === 401) window.dispatchEvent(new Event('serdunkin:unauthorized'))
      let message = `Request failed (${response.status}).`
      try {
        message = (await response.json()).detail || message
      } catch {
        // The stream endpoint can fail before sending an event stream.
      }
      throw new ApiError(message, response.status, Number(response.headers.get('Retry-After') || 0))
    }
    if (!response.body) throw new ApiError('The server did not start a response stream.', 502)
    const reader = response.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    while (true) {
      const { done, value } = await reader.read()
      buffer += decoder.decode(value, { stream: !done })
      const events = buffer.split('\n\n')
      buffer = events.pop() || ''
      for (const raw of events) {
        const event = raw.match(/^event:\s*(.+)$/m)?.[1]
        const data = raw.match(/^data:\s*(.+)$/m)?.[1]
        if (event && data) onEvent(event, JSON.parse(data) as Record<string, unknown>)
      }
      if (done) break
    }
  },
  speak: async (text: string) => {
    const response = await fetch('/api/speak', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text }),
    })
    if (!response.ok) {
      if (response.status === 401) window.dispatchEvent(new Event('serdunkin:unauthorized'))
      const body = await response.json().catch(() => ({}))
      throw new ApiError(body.detail || 'Speech generation failed.', response.status)
    }
    return response.blob()
  },
  memories: (q = '', category = '') => {
    const query = new URLSearchParams()
    if (q) query.set('q', q)
    if (category) query.set('category', category)
    return request<Memory[]>(`/api/memories${query.size ? `?${query}` : ''}`)
  },
  createMemory: (body: { text: string; category: string; pinned?: boolean }) =>
    request<Memory>('/api/memories', json(body)),
  updateMemory: (id: string, body: Partial<Memory>) =>
    request<Memory>(`/api/memories/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
  deleteMemory: (id: string) =>
    request<{ ok: boolean }>(`/api/memories/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  approveMemory: (id: string) =>
    request<Memory>(`/api/memories/${encodeURIComponent(id)}/approve`, json({})),
  rejectMemory: (id: string) =>
    request<{ ok: boolean }>(`/api/memories/${encodeURIComponent(id)}/reject`, json({})),
  exportMemories: () => request<{ memories: Memory[] }>('/api/memories/export'),
  importMemories: (memories: unknown[]) =>
    request<{ imported: number }>('/api/memories/import', json({ memories })),
  clearMemories: () => request<{ ok: boolean }>('/api/memories', {
    method: 'DELETE',
    body: JSON.stringify({ confirm: 'DELETE' }),
  }),
  settings: () => request<Settings>('/api/settings'),
  saveSettings: (settings: Partial<Settings>) =>
    request<Settings>('/api/settings', { method: 'PUT', body: JSON.stringify(settings) }),
  connections: () => request<Array<{ provider: string; status: string; masked: string }>>('/api/connections'),
  models: () => request<{ models: string[] }>('/api/models'),
  usage: (days = 30) => request<{ days: number; rows: Array<Record<string, unknown>> }>(
    `/api/reports/usage?days=${days}`,
  ),
  latency: () => request<{
    averages: Array<Record<string, unknown>>
    recent: Array<Record<string, unknown>>
  }>('/api/reports/latency'),
  health: () => request<{ results: Array<Record<string, unknown>> }>('/api/health/check', json({})),
  digests: () => request<Array<Record<string, unknown>>>('/api/digests'),
  createDigest: (period: 'day' | 'week') =>
    request<Record<string, unknown>>('/api/digests', json({ period })),
  exportDigest: async (id: string, format: 'md' | 'json'): Promise<Blob> => {
    const response = await fetch(
      `/api/digests/${encodeURIComponent(id)}/export?format=${format}`,
      { credentials: 'same-origin' },
    )
    if (!response.ok) {
      if (response.status === 401) window.dispatchEvent(new Event('serdunkin:unauthorized'))
      throw new ApiError('Could not export digest.', response.status)
    }
    return response.blob()
  },
  exportData: () => request<Record<string, unknown>>('/api/export'),
  importData: (data: unknown) => request<Record<string, unknown>>('/api/import', json(data)),
  clearData: () => request<{ ok: boolean }>('/api/data', {
    method: 'DELETE',
    body: JSON.stringify({ confirm: 'DELETE' }),
  }),
}

export function downloadJson(filename: string, value: unknown): void {
  const url = URL.createObjectURL(new Blob([JSON.stringify(value, null, 2)], { type: 'application/json' }))
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  anchor.click()
  URL.revokeObjectURL(url)
}
