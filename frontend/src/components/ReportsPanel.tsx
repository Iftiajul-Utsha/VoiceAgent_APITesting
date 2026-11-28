import { useEffect, useState } from 'react'
import { api } from '../api'

type Tab = 'usage' | 'latency' | 'health' | 'digests'
type Row = Record<string, unknown>

const tabs: Tab[] = ['usage', 'latency', 'health', 'digests']

export function ReportsPanel({ toast }: { toast: (message: string) => void }) {
  const [tab, setTab] = useState<Tab>('usage')
  const [usage, setUsage] = useState<Row[]>([])
  const [latency, setLatency] = useState<{ averages: Row[]; recent: Row[] }>({ averages: [], recent: [] })
  const [health, setHealth] = useState<Row[]>([])
  const [digests, setDigests] = useState<Row[]>([])
  const [allowance, setAllowance] = useState(20000)
  const [busy, setBusy] = useState(false)

  async function load() {
    try {
      if (tab === 'usage') {
        const [report, settings] = await Promise.all([api.usage(), api.settings()])
        setUsage(report.rows)
        setAllowance(settings.elevenlabs_allowance_chars)
      } else if (tab === 'latency') {
        setLatency(await api.latency())
      } else if (tab === 'digests') {
        setDigests(await api.digests())
      }
    } catch (error) {
      toast(error instanceof Error ? error.message : 'Could not load report.')
    }
  }

  useEffect(() => { void load() }, [tab])

  async function runHealth() {
    setBusy(true)
    try {
      const result = await api.health()
      setHealth(result.results)
      setTab('health')
    } catch (error) {
      toast(error instanceof Error ? error.message : 'Health check failed.')
    } finally {
      setBusy(false)
    }
  }

  async function generate(period: 'day' | 'week') {
    setBusy(true)
    try {
      await api.createDigest(period)
      setDigests(await api.digests())
      setTab('digests')
    } catch (error) {
      toast(error instanceof Error ? error.message : 'Could not generate digest.')
    } finally {
      setBusy(false)
    }
  }

  async function exportDigest(digest: Row, format: 'md' | 'json') {
    try {
      const content = await api.exportDigest(String(digest.id), format)
      const blob = content instanceof Blob
        ? content
        : new Blob([typeof content === 'string' ? content : JSON.stringify(content, null, 2)])
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = `serdunkin-digest-${digest.period}.${format}`
      link.click()
      URL.revokeObjectURL(url)
    } catch (error) {
      toast(error instanceof Error ? error.message : 'Could not export digest.')
    }
  }

  const elevenlabsChars = usage
    .filter((row) => row.provider === 'elevenlabs' && row.unit_type === 'chars')
    .reduce((sum, row) => sum + Number(row.units || 0), 0)
  const geminiSeconds = usage
    .filter((row) => row.provider === 'gemini' && row.unit_type === 'seconds')
    .reduce((sum, row) => sum + Number(row.units || 0), 0)

  return (
    <section className="reports-panel">
      <nav className="report-tabs" aria-label="Report tabs">
        {tabs.map((item) => (
          <button
            className="report-tab"
            key={item}
            type="button"
            aria-pressed={tab === item}
            onClick={() => setTab(item)}
          >
            {item[0].toUpperCase() + item.slice(1)}
          </button>
        ))}
      </nav>
      {tab === 'usage' && (
        <section>
          <h3>Usage in the last 30 days</h3>
          <p>ElevenLabs: {elevenlabsChars} / {allowance} estimated characters</p>
          <p>Gemini Live: {(geminiSeconds / 60).toFixed(1)} minutes</p>
          {!usage.length ? <p>No usage recorded yet.</p> : (
            <div className="table-scroll">
              <table>
                <thead><tr><th>Day</th><th>Provider</th><th>Unit</th><th>Requests</th><th>Units</th><th>Successes</th></tr></thead>
                <tbody>{usage.map((row, index) => (
                  <tr key={`${row.day}-${row.provider}-${row.unit_type}-${index}`}>
                    <td>{String(row.day)}</td><td>{String(row.provider)}</td><td>{String(row.unit_type)}</td>
                    <td>{String(row.requests)}</td><td>{String(row.units)}</td><td>{String(row.successes)}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          )}
        </section>
      )}
      {tab === 'latency' && (
        <section>
          <h3>Average latency</h3>
          <table>
            <thead><tr><th>Provider</th><th>Kind</th><th>First response</th><th>Total</th><th>Calls</th></tr></thead>
            <tbody>{latency.averages.map((row, index) => (
              <tr key={`${row.provider}-${row.kind}-${index}`}>
                <td>{String(row.provider)}</td><td>{String(row.kind)}</td>
                <td>{String(row.average_first_ms ?? '—')} ms</td><td>{String(row.average_total_ms ?? '—')} ms</td>
                <td>{String(row.calls)}</td>
              </tr>
            ))}</tbody>
          </table>
          <h3>Last 20 calls</h3>
          <pre>{JSON.stringify(latency.recent, null, 2)}</pre>
        </section>
      )}
      {tab === 'health' && (
        <section>
          <h3>Provider health</h3>
          <button type="button" disabled={busy} onClick={() => void runHealth()}>
            {busy ? 'Checking…' : 'Run key check'}
          </button>
          {!health.length ? <p>Run a check to test provider connectivity.</p> : (
            <ul>{health.map((item) => (
              <li key={String(item.provider)}>
                <strong>{String(item.provider)}: {item.ok ? 'OK' : 'FAIL'}</strong>
                {' · '}HTTP {String(item.status ?? '—')}
                {' · '}{Number(item.total_ms || 0).toFixed(1)} ms
                {item.error ? <p>{String(item.error)}</p> : null}
              </li>
            ))}</ul>
          )}
        </section>
      )}
      {tab === 'digests' && (
        <section>
          <h3>Conversation digests</h3>
          <button type="button" disabled={busy} onClick={() => void generate('day')}>Generate daily</button>
          <button type="button" disabled={busy} onClick={() => void generate('week')}>Generate weekly</button>
          {!digests.length ? <p>No digests yet.</p> : (
            <ul>{digests.map((digest) => (
              <li key={String(digest.id)}>
                <strong>{String(digest.period)} · {String(digest.created_at)}</strong>
                <p>{String(digest.content)}</p>
                <button type="button" onClick={() => void exportDigest(digest, 'md')}>Export Markdown</button>
                <button type="button" onClick={() => void exportDigest(digest, 'json')}>Export JSON</button>
              </li>
            ))}</ul>
          )}
        </section>
      )}
    </section>
  )
}
