import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, downloadJson, type Settings } from '../api'

const initialSettings: Settings = {
  persona: '',
  thinking_default: false,
  auto_speak: false,
  auto_suggest_memories: false,
  auto_summarize: false,
  auto_lock_minutes: 15,
  elevenlabs_voice_id: '',
  elevenlabs_allowance_chars: 20000,
  reduce_effects: false,
}

export function SettingsPanel({
  toast,
  onReduceEffects,
  onAutoLockChange,
}: {
  toast: (message: string) => void
  onReduceEffects: (value: boolean) => void
  onAutoLockChange: (minutes: number) => void
}) {
  const [settings, setSettings] = useState<Settings>(initialSettings)
  const [connections, setConnections] = useState<Array<{ provider: string; status: string; masked: string }>>([])
  const [models, setModels] = useState<string[]>([])
  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [loading, setLoading] = useState(true)
  const fileRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    Promise.all([api.settings(), api.connections(), api.models()]).then(([values, providers, modelList]) => {
      setSettings(values)
      setConnections(providers)
      setModels(modelList.models)
    }).catch((error) => toast(error.message)).finally(() => setLoading(false))
  }, [])

  async function save(patch: Partial<Settings>) {
    try {
      const updated = await api.saveSettings(patch)
      setSettings(updated)
      if (patch.reduce_effects !== undefined) onReduceEffects(patch.reduce_effects)
      if (patch.auto_lock_minutes !== undefined) onAutoLockChange(patch.auto_lock_minutes)
    } catch (error) {
      toast(error instanceof Error ? error.message : 'Could not save setting.')
    }
  }

  async function changePassword(event: FormEvent) {
    event.preventDefault()
    try {
      await api.changePassword(currentPassword, newPassword)
      setCurrentPassword('')
      setNewPassword('')
      toast('Password changed. Sign in again with your new password.')
      window.dispatchEvent(new Event('serdunkin:unauthorized'))
    } catch (error) {
      toast(error instanceof Error ? error.message : 'Could not change password.')
    }
  }

  async function exportData() {
    try {
      downloadJson('serdunkin-data.json', await api.exportData())
    } catch (error) {
      toast(error instanceof Error ? error.message : 'Could not export data.')
    }
  }

  async function importFile(file?: File) {
    if (!file) return
    try {
      const data = JSON.parse(await file.text())
      await api.importData(data)
      toast('Data imported.')
    } catch (error) {
      toast(error instanceof Error ? error.message : 'Could not import data.')
    } finally {
      if (fileRef.current) fileRef.current.value = ''
    }
  }

  async function clearAll() {
    if (!window.confirm('Delete all chats, memories, reports and digests? This cannot be undone.')) return
    try {
      await api.clearData()
      toast('All app data was cleared.')
    } catch (error) {
      toast(error instanceof Error ? error.message : 'Could not clear data.')
    }
  }

  if (loading) return <p role="status">Loading settings…</p>

  return (
    <div className="settings-panel">
      <section>
        <h3>Account</h3>
        <form onSubmit={changePassword}>
          <label>
            Current password
            <input type="password" autoComplete="current-password" value={currentPassword} onChange={(event) => setCurrentPassword(event.target.value)} />
          </label>
          <label>
            New password (at least 8 characters)
            <input type="password" autoComplete="new-password" minLength={8} value={newPassword} onChange={(event) => setNewPassword(event.target.value)} />
          </label>
          <button type="submit" disabled={!currentPassword || newPassword.length < 8}>Change password</button>
        </form>
        <label>
          Auto-lock after minutes (0 disables)
          <input
            type="number"
            min={0}
            max={1440}
            value={settings.auto_lock_minutes}
            onChange={(event) => setSettings({ ...settings, auto_lock_minutes: Number(event.target.value) })}
            onBlur={() => void save({ auto_lock_minutes: settings.auto_lock_minutes })}
          />
        </label>
      </section>
      <section>
        <h3>Connections</h3>
        <ul>{connections.map((connection) => (
          <li key={connection.provider}>
            {connection.provider}: {connection.status} {connection.masked}
          </li>
        ))}</ul>
      </section>
      <section>
        <h3>Brain and Voice</h3>
        <label>
          Model
          <select value={models[0] || ''} disabled>
            {models.map((model) => <option key={model}>{model}</option>)}
          </select>
        </label>
        <label>
          ElevenLabs voice ID
          <input
            value={settings.elevenlabs_voice_id}
            onChange={(event) => setSettings({ ...settings, elevenlabs_voice_id: event.target.value })}
            onBlur={() => void save({ elevenlabs_voice_id: settings.elevenlabs_voice_id })}
          />
        </label>
        <label>
          Estimated ElevenLabs character allowance
          <input
            type="number"
            min={0}
            value={settings.elevenlabs_allowance_chars}
            onChange={(event) => setSettings({ ...settings, elevenlabs_allowance_chars: Number(event.target.value) })}
            onBlur={() => void save({ elevenlabs_allowance_chars: settings.elevenlabs_allowance_chars })}
          />
        </label>
        <label><input type="checkbox" checked={settings.auto_speak} onChange={(event) => {
          const value = event.target.checked
          setSettings({ ...settings, auto_speak: value })
          void save({ auto_speak: value })
        }} /> Auto-speak replies</label>
        <label><input type="checkbox" checked={settings.thinking_default} onChange={(event) => {
          const value = event.target.checked
          setSettings({ ...settings, thinking_default: value })
          void save({ thinking_default: value })
        }} /> Thinking by default</label>
      </section>
      <section>
        <h3>Memory behavior</h3>
        <label><input type="checkbox" checked={settings.auto_suggest_memories} onChange={(event) => {
          const value = event.target.checked
          setSettings({ ...settings, auto_suggest_memories: value })
          void save({ auto_suggest_memories: value })
        }} /> Suggest durable memories for approval</label>
        <label><input type="checkbox" checked={settings.auto_summarize} onChange={(event) => {
          const value = event.target.checked
          setSettings({ ...settings, auto_summarize: value })
          void save({ auto_summarize: value })
        }} /> Summarize long chats automatically</label>
      </section>
      <section>
        <h3>Persona</h3>
        <label htmlFor="persona">System prompt</label>
        <textarea
          id="persona"
          rows={6}
          value={settings.persona}
          onChange={(event) => setSettings({ ...settings, persona: event.target.value })}
          onBlur={() => void save({ persona: settings.persona })}
        />
      </section>
      <section>
        <h3>Data</h3>
        <button type="button" onClick={() => void exportData()}>Export all data</button>
        <button type="button" onClick={() => fileRef.current?.click()}>Import all data</button>
        <input ref={fileRef} type="file" accept="application/json,.json" hidden onChange={(event) => void importFile(event.target.files?.[0])} />
        <button type="button" onClick={() => void clearAll()}>Clear all data</button>
      </section>
      <section>
        <h3>Performance</h3>
        <label><input type="checkbox" checked={settings.reduce_effects} onChange={(event) => {
          const value = event.target.checked
          setSettings({ ...settings, reduce_effects: value })
          void save({ reduce_effects: value })
        }} /> Reduce effects</label>
      </section>
    </div>
  )
}
