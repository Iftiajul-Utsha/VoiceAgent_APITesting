import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { api, type ChatMessage, type ChatSession } from '../api'

export function ChatPanel({
  initialPrompt,
  clearInitialPrompt,
  toast,
}: {
  initialPrompt: string
  clearInitialPrompt: () => void
  toast: (message: string) => void
}) {
  const [sessions, setSessions] = useState<ChatSession[]>([])
  const [sessionId, setSessionId] = useState<string | null>(null)
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [draft, setDraft] = useState('')
  const [search, setSearch] = useState('')
  const [memoryEnabled, setMemoryEnabled] = useState(true)
  const [thinking, setThinking] = useState(false)
  const [streamText, setStreamText] = useState('')
  const [reasoningText, setReasoningText] = useState('')
  const [sending, setSending] = useState(false)
  const [spokenChars, setSpokenChars] = useState(0)
  const [allowance, setAllowance] = useState(20000)
  const abortRef = useRef<AbortController | null>(null)
  const threadRef = useRef<HTMLDivElement>(null)
  const submittedPromptRef = useRef('')

  async function loadSessions() {
    try {
      setSessions(await api.sessions())
    } catch (error) {
      toast(error instanceof Error ? error.message : 'Could not load chats.')
    }
  }

  useEffect(() => {
    void loadSessions()
    api.settings().then((settings) => {
      setThinking(settings.thinking_default)
      setAllowance(settings.elevenlabs_allowance_chars)
    }).catch((error) => toast(error.message))
  }, [])

  useEffect(() => {
    if (!sessionId) {
      setMessages([])
      return
    }
    let active = true
    api.messages(sessionId).then((rows) => {
      if (active) setMessages(rows)
    }).catch((error) => toast(error.message))
    return () => { active = false }
  }, [sessionId])

  useEffect(() => {
    threadRef.current?.scrollTo({ top: threadRef.current.scrollHeight })
  }, [messages, streamText])

  async function chooseSession(id: string) {
    setSessionId(id)
    setStreamText('')
  }

  async function startNewChat() {
    try {
      const session = await api.createSession()
      setSessionId(session.id)
      setMessages([])
      await loadSessions()
    } catch (error) {
      toast(error instanceof Error ? error.message : 'Could not create a chat.')
    }
  }

  async function send(content = draft) {
    const text = content.trim()
    if (!text || sending) return
    setDraft('')
    setSending(true)
    setStreamText('')
    setReasoningText('')
    const controller = new AbortController()
    abortRef.current = controller
    let resultingSessionId = sessionId
    setMessages((items) => [...items, {
      id: `pending-${Date.now()}`,
      session_id: sessionId || '',
      role: 'user',
      content: text,
      source: 'text',
      first_token_ms: null,
      total_ms: null,
      truncated: 0,
      created_at: new Date().toISOString(),
    }])
    let finalText = ''
    try {
      await api.chat(
        { session_id: sessionId, message: text, memory_enabled: memoryEnabled, thinking },
        controller.signal,
        (event, data) => {
          if (event === 'session' && typeof data.id === 'string') {
            resultingSessionId = data.id
            setSessionId(data.id)
            void loadSessions()
          } else if (event === 'token' && typeof data.text === 'string') {
            finalText += data.text
            setStreamText((value) => value + data.text)
          } else if (event === 'reasoning' && typeof data.text === 'string') {
            setReasoningText((value) => value + data.text)
          } else if (event === 'error') {
            toast(typeof data.message === 'string' ? data.message : 'The assistant could not respond.')
          }
        },
      )
      if (resultingSessionId) {
        const rows = await api.messages(resultingSessionId)
        setMessages(rows)
      } else {
        await loadSessions()
      }
      if (finalText) {
        try {
          const settings = await api.settings()
          if (settings.auto_speak) await playSpeech(finalText)
        } catch (error) {
          toast(error instanceof Error ? error.message : 'Automatic speech failed.')
        }
      }
    } catch (error) {
      if (!(error instanceof DOMException && error.name === 'AbortError')) {
        toast(error instanceof Error ? error.message : 'Chat failed.')
      } else if (resultingSessionId) {
        try {
          setMessages(await api.messages(resultingSessionId))
        } catch (refreshError) {
          toast(refreshError instanceof Error ? refreshError.message : 'Could not load partial reply.')
        }
      }
    } finally {
      setSending(false)
      setStreamText('')
      abortRef.current = null
      await loadSessions()
    }
  }

  async function playSpeech(text: string) {
    const audio = await api.speak(text)
    setSpokenChars((count) => count + text.length)
    const url = URL.createObjectURL(audio)
    const player = new Audio(url)
    player.onended = () => URL.revokeObjectURL(url)
    await player.play()
  }

  function onInputKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault()
      void send()
    }
  }

  async function rename(session: ChatSession) {
    const title = window.prompt('Rename chat', session.title)
    if (!title?.trim()) return
    try {
      await api.renameSession(session.id, title.trim())
      await loadSessions()
    } catch (error) {
      toast(error instanceof Error ? error.message : 'Could not rename chat.')
    }
  }

  async function remove(session: ChatSession) {
    if (!window.confirm(`Delete “${session.title}” and its messages?`)) return
    try {
      await api.deleteSession(session.id)
      if (sessionId === session.id) {
        setSessionId(null)
        setMessages([])
      }
      await loadSessions()
    } catch (error) {
      toast(error instanceof Error ? error.message : 'Could not delete chat.')
    }
  }

  useEffect(() => {
    if (!initialPrompt || submittedPromptRef.current === initialPrompt) return
    submittedPromptRef.current = initialPrompt
    clearInitialPrompt()
    void send(initialPrompt)
  }, [initialPrompt])

  return (
    <div className="chat-layout">
      <aside className="panel-sidebar" aria-label="Chat sessions">
        <button type="button" onClick={() => void startNewChat()}>New chat</button>
        <label>
          Search chats
          <input value={search} onChange={(event) => setSearch(event.target.value)} />
        </label>
        <ul className="session-list">
          {sessions.filter((item) => item.title.toLowerCase().includes(search.toLowerCase())).map((session) => (
            <li key={session.id} aria-current={session.id === sessionId ? 'page' : undefined}>
              <button type="button" onClick={() => void chooseSession(session.id)}>{session.title}</button>
              <button type="button" aria-label={`Rename ${session.title}`} onClick={() => void rename(session)}>Rename</button>
              <button type="button" aria-label={`Delete ${session.title}`} onClick={() => void remove(session)}>Delete</button>
            </li>
          ))}
          {!sessions.length && <li>No chats yet.</li>}
        </ul>
      </aside>
      <section className="chat-thread">
        <header className="chat-controls">
          <label><input type="checkbox" checked={memoryEnabled} onChange={(event) => setMemoryEnabled(event.target.checked)} /> Use memory</label>
          <label><input type="checkbox" checked={thinking} onChange={(event) => setThinking(event.target.checked)} /> Thinking</label>
          {sending && <button type="button" onClick={() => abortRef.current?.abort()}>Stop</button>}
        </header>
        <div className="thread-messages" ref={threadRef} aria-live="polite">
          {!messages.length && !sending && <p>Start a conversation with SerDunkin.</p>}
          {messages.map((message) => (
            <article className={`message message-${message.role}`} key={message.id}>
              <h3>{message.role === 'user' ? 'You' : 'SerDunkin'}</h3>
              <p>{message.content}</p>
              {message.truncated ? <p role="status">Reply stopped early.</p> : null}
              {message.role === 'assistant' && (
                <>
                  <p className="message-timing">
                    First token: {message.first_token_ms == null ? '—' : `${Math.round(message.first_token_ms)} ms`}
                    {' · '}Total: {message.total_ms == null ? '—' : `${Math.round(message.total_ms)} ms`}
                  </p>
                  <div className="message-actions">
                    <button type="button" onClick={() => void navigator.clipboard.writeText(message.content).then(() => toast('Copied.'))}>Copy</button>
                    <button type="button" onClick={() => void api.createMemory({
                      text: message.content,
                      category: 'other',
                    }).then(() => toast('Saved as a memory.')).catch((error) => toast(error.message))}>Remember this</button>
                    <button type="button" onClick={() => void playSpeech(message.content).catch((error) => toast(error.message))}>
                      Speak ({message.content.length}) · {spokenChars + message.content.length}/{allowance} chars
                    </button>
                  </div>
                </>
              )}
            </article>
          ))}
          {streamText && (
            <article className="message message-assistant">
              <h3>SerDunkin</h3>
              {reasoningText && <details><summary>Thinking</summary><p aria-live="polite">{reasoningText}</p></details>}
              <p>{streamText}</p>
              <p aria-live="polite">Replying…</p>
            </article>
          )}
        </div>
        <form className="chat-input-bar" onSubmit={(event: FormEvent) => { event.preventDefault(); void send() }}>
          <label className="sr-only" htmlFor="chat-input">Message SerDunkin</label>
          <textarea
            id="chat-input"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={onInputKeyDown}
            placeholder="Write a message..."
            rows={2}
          />
          <button type="submit" disabled={!draft.trim() || sending}>Send</button>
          <button type="button" onClick={() => toast('Voice mode is planned for Phase 2.')}>Mic</button>
        </form>
      </section>
    </div>
  )
}
