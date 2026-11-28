import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, downloadJson, type Memory } from '../api'

const categories = ['profile', 'preferences', 'projects', 'other'] as const

export function MemoryPanel({ toast }: { toast: (message: string) => void }) {
  const [items, setItems] = useState<Memory[]>([])
  const [query, setQuery] = useState('')
  const [category, setCategory] = useState('')
  const [text, setText] = useState('')
  const [newCategory, setNewCategory] = useState('other')
  const [loading, setLoading] = useState(true)
  const fileRef = useRef<HTMLInputElement>(null)

  async function load() {
    setLoading(true)
    try {
      setItems(await api.memories(query, category))
    } catch (error) {
      toast(error instanceof Error ? error.message : 'Could not load memories.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { void load() }, [query, category])

  async function add(event: FormEvent) {
    event.preventDefault()
    if (!text.trim()) return
    try {
      await api.createMemory({ text: text.trim(), category: newCategory })
      setText('')
      await load()
      toast('Memory saved.')
    } catch (error) {
      toast(error instanceof Error ? error.message : 'Could not save memory.')
    }
  }

  async function edit(item: Memory) {
    const updated = window.prompt('Edit memory', item.text)
    if (!updated?.trim()) return
    try {
      await api.updateMemory(item.id, { text: updated.trim() })
      await load()
    } catch (error) {
      toast(error instanceof Error ? error.message : 'Could not update memory.')
    }
  }

  async function togglePin(item: Memory) {
    try {
      await api.updateMemory(item.id, { pinned: !item.pinned })
      await load()
    } catch (error) {
      toast(error instanceof Error ? error.message : 'Could not update memory.')
    }
  }

  async function remove(item: Memory) {
    if (!window.confirm('Delete this memory?')) return
    try {
      await api.deleteMemory(item.id)
      await load()
    } catch (error) {
      toast(error instanceof Error ? error.message : 'Could not delete memory.')
    }
  }

  async function approve(item: Memory) {
    try {
      await api.approveMemory(item.id)
      await load()
    } catch (error) {
      toast(error instanceof Error ? error.message : 'Could not approve memory.')
    }
  }

  async function reject(item: Memory) {
    try {
      await api.rejectMemory(item.id)
      await load()
    } catch (error) {
      toast(error instanceof Error ? error.message : 'Could not reject memory.')
    }
  }

  async function exportAll() {
    try {
      downloadJson('serdunkin-memories.json', await api.exportMemories())
    } catch (error) {
      toast(error instanceof Error ? error.message : 'Could not export memories.')
    }
  }

  async function importFile(file?: File) {
    if (!file) return
    try {
      const parsed = JSON.parse(await file.text())
      const memories = Array.isArray(parsed) ? parsed : parsed.memories
      if (!Array.isArray(memories)) throw new Error('The file must contain a memories list.')
      const result = await api.importMemories(memories)
      toast(`Imported ${result.imported} memories.`)
      await load()
    } catch (error) {
      toast(error instanceof Error ? error.message : 'Could not import memories.')
    } finally {
      if (fileRef.current) fileRef.current.value = ''
    }
  }

  async function clearAll() {
    if (!window.confirm('Delete every memory? This cannot be undone.')) return
    try {
      await api.clearMemories()
      await load()
    } catch (error) {
      toast(error instanceof Error ? error.message : 'Could not clear memories.')
    }
  }

  return (
    <section className="memory-panel">
      <div className="memory-tools">
        <label>
          Search memories
          <input value={query} onChange={(event) => setQuery(event.target.value)} />
        </label>
        <label>
          Category
          <select value={category} onChange={(event) => setCategory(event.target.value)}>
            <option value="">All categories</option>
            {categories.map((item) => <option key={item} value={item}>{item}</option>)}
          </select>
        </label>
      </div>
      <form className="memory-add-form" onSubmit={add}>
        <label htmlFor="memory-text">Add a memory</label>
        <textarea id="memory-text" value={text} onChange={(event) => setText(event.target.value)} maxLength={2000} />
        <label>
          Category
          <select value={newCategory} onChange={(event) => setNewCategory(event.target.value)}>
            {categories.map((item) => <option key={item} value={item}>{item}</option>)}
          </select>
        </label>
        <button type="submit" disabled={!text.trim()}>Save memory</button>
      </form>
      <div className="memory-actions">
        <button type="button" onClick={() => void exportAll()}>Export JSON</button>
        <button type="button" onClick={() => fileRef.current?.click()}>Import JSON</button>
        <input
          ref={fileRef}
          type="file"
          accept="application/json,.json"
          aria-label="Choose a memory import file"
          hidden
          onChange={(event) => void importFile(event.target.files?.[0])}
        />
        <button type="button" onClick={() => void clearAll()}>Clear all</button>
      </div>
      {loading ? <p role="status">Loading memories…</p> : null}
      {!loading && !items.length ? <p>No memories found.</p> : null}
      <ul className="memory-list">
        {items.map((item) => (
          <li className="memory-item" key={item.id}>
            <p>{item.text}</p>
            <p>{item.category} · {item.source} · {item.status}{item.pinned ? ' · pinned' : ''}</p>
            <div>
              {item.status === 'pending' ? (
                <>
                  <button type="button" onClick={() => void approve(item)}>Approve</button>
                  <button type="button" onClick={() => void reject(item)}>Reject</button>
                </>
              ) : (
                <>
                  <button type="button" onClick={() => void togglePin(item)}>{item.pinned ? 'Unpin' : 'Pin'}</button>
                  <button type="button" onClick={() => void edit(item)}>Edit</button>
                  <button type="button" onClick={() => void remove(item)}>Delete</button>
                </>
              )}
            </div>
          </li>
        ))}
      </ul>
    </section>
  )
}
