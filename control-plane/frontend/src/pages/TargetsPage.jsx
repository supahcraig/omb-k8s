import { useEffect, useState } from 'react'
import { createTarget, updateTarget, deleteTarget, testTargetConnection, testClusterConnection, getScrapeHealth } from '../api.js'
import { useSettings } from '../context/SettingsContext.jsx'
import TargetForm from '../components/TargetForm.jsx'
import { formatZones } from '../lib/targetUtils.js'

function metricsSummary(prometheus) {
  if (prometheus?.scrape_yaml) return 'Scrape YAML'
  const n = prometheus?.scrape_targets?.length || 0
  return n ? `${n} scrape target${n !== 1 ? 's' : ''}` : '—'
}

// Said on every save, so a scrape config that did not make it is noticed at once.
function metricsNote(saved) {
  return saved?.prometheus?.scrape_yaml || saved?.prometheus?.scrape_targets?.length
    ? ' with broker metrics'
    : ' without broker metrics (nothing is set on the Prometheus tab)'
}

// What the in-cluster Prometheus says about a target's metrics. `health` is
// undefined when Prometheus could not be asked; then only what is saved is shown.
function ScrapeStatus({ prometheus, health }) {
  if (!health || health.state === 'unknown') return <span>{metricsSummary(prometheus)}</span>
  switch (health.state) {
    case 'up':
      return <span style={{ color: 'var(--color-success, #4ade80)' }} title={`${health.up} endpoint${health.up !== 1 ? 's' : ''} up`}>✓ Scraping</span>
    case 'partial':
      return (
        <span style={{ color: 'var(--color-warning, #fbbf24)' }}>
          ⚠ {health.down} of {health.up + health.down} endpoints failing
          {health.error && <div className="text-small">{health.error}</div>}
        </span>
      )
    case 'down':
      return (
        <span style={{ color: 'var(--color-error, #f87171)' }}>
          ✗ Not scraping
          {health.error && <div className="text-small">{health.error}</div>}
        </span>
      )
    case 'pending':
      return <span title="Prometheus takes a minute or two to load a new or changed scrape config. Until it has, its last result is for the old config, so it is not shown.">Waiting for Prometheus to pick up the change…</span>
    default:
      return <span>Not set up</span>
  }
}

const SCRAPE_HEALTH_POLL_MS = 15000

export default function TargetsPage() {
  const { targets, loadError, reload } = useSettings()
  // null = list only, 'new' = add form, otherwise the target being edited
  const [editing, setEditing] = useState(null)
  const [notice, setNotice] = useState(null)        // { type, text }
  const [testing, setTesting] = useState(null)      // target id being tested
  const [testResults, setTestResults] = useState({}) // id -> { success, message }
  const [deleting, setDeleting] = useState(null)
  const [scrapeHealth, setScrapeHealth] = useState({}) // target id -> { state, up, down, error }

  async function loadScrapeHealth() {
    try {
      const result = await getScrapeHealth()
      setScrapeHealth(result?.available ? result.targets || {} : {})
    } catch {
      setScrapeHealth({})
    }
  }

  // Polled: a new scrape config takes a minute or so to show up in Prometheus.
  useEffect(() => {
    loadScrapeHealth()
    const timer = setInterval(loadScrapeHealth, SCRAPE_HEALTH_POLL_MS)
    return () => clearInterval(timer)
  }, [])

  async function handleSave(body) {
    if (editing === 'new') {
      const created = await createTarget(body)
      setNotice({ type: 'success', text: `Target "${created.name}" added${metricsNote(created)}.` })
    } else {
      const updated = await updateTarget(editing.id, body)
      setNotice({ type: 'success', text: `Target "${updated.name}" saved${metricsNote(updated)}.` })
      setTestResults(prev => { const next = { ...prev }; delete next[editing.id]; return next })
    }
    setEditing(null)
    await reload()
    loadScrapeHealth()
  }

  async function handleTest(target) {
    setTesting(target.id)
    try {
      const result = await testTargetConnection(target.id)
      setTestResults(prev => ({ ...prev, [target.id]: result }))
    } catch (e) {
      setTestResults(prev => ({ ...prev, [target.id]: { success: false, message: e.message } }))
    } finally {
      setTesting(null)
    }
  }

  async function handleDelete(target) {
    if (!window.confirm(`Delete target "${target.name}"? Past runs keep showing its name.`)) return
    setDeleting(target.id)
    setNotice(null)
    try {
      await deleteTarget(target.id)
      setNotice({ type: 'success', text: `Target "${target.name}" deleted.` })
      await reload()
    } catch (e) {
      setNotice({ type: 'error', text: e.message })
    } finally {
      setDeleting(null)
    }
  }

  if (targets === undefined) return <div className="text-muted mt-20">Loading targets…</div>

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Targets</h1>
          <div className="text-muted text-small">The clusters you benchmark. Every run is pointed at one.</div>
        </div>
        {editing === null && (
          <button type="button" className="btn btn-primary" onClick={() => { setEditing('new'); setNotice(null) }}>
            Add target
          </button>
        )}
      </div>

      {loadError && <div className="alert alert-error">Failed to load targets: {loadError}</div>}
      {notice && <div className={`alert alert-${notice.type}`}>{notice.text}</div>}

      {editing !== null && (
        <div className="card mb-20" style={{ maxWidth: 760 }}>
          <div className="card-header">
            <h3 style={{ margin: 0 }}>{editing === 'new' ? 'Add target' : `Edit ${editing.name}`}</h3>
          </div>
          <div className="card-body">
            <TargetForm
              key={editing === 'new' ? 'new' : editing.id}
              initial={editing === 'new' ? null : editing}
              onSave={handleSave}
              onTest={cluster => testClusterConnection({ cluster, target_id: editing === 'new' ? null : editing.id })}
              onCancel={() => setEditing(null)}
            />
          </div>
        </div>
      )}

      <div className="card">
        <table className="data-table">
          <thead>
            <tr>
              <th>Name</th>
              <th>Seed brokers</th>
              <th>Zones</th>
              <th>Broker metrics</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {targets.length === 0 ? (
              <tr>
                <td colSpan={5} className="text-muted" style={{ textAlign: 'center', padding: '24px 0' }}>
                  No targets yet. Add the cluster you want to benchmark to get started.
                </td>
              </tr>
            ) : targets.map(target => {
              const result = testResults[target.id]
              return (
                <tr key={target.id} style={{ cursor: 'pointer' }} title={`Edit ${target.name}`}
                  onClick={() => { setEditing(target); setNotice(null) }}>
                  <td style={{ fontWeight: 600 }}>{target.name}</td>
                  <td style={{ fontFamily: 'monospace', fontSize: 12 }}>
                    <span>{target.cluster.bootstrap_servers}</span>
                    {result && (
                      <div className={`test-result ${result.success ? 'success' : 'error'}`} style={{ fontFamily: 'inherit' }}>
                        <span>{result.success ? '✓' : '✗'}</span>
                        <span>Brokers: {result.message}</span>
                      </div>
                    )}
                    {/* Fetched directly by the control plane, so it does not wait on Prometheus. */}
                    {result?.metrics && (result.metrics.success === null ? (
                      <div className="text-muted text-small" style={{ fontFamily: 'inherit', marginTop: 4 }}>
                        Metrics: {result.metrics.message}
                      </div>
                    ) : (
                      <div className={`test-result ${result.metrics.success ? 'success' : 'error'}`} style={{ fontFamily: 'inherit' }}>
                        <span>{result.metrics.success ? '✓' : '✗'}</span>
                        <span>Metrics: {result.metrics.message}</span>
                      </div>
                    ))}
                  </td>
                  <td>{formatZones(target.zones)}</td>
                  <td className="text-muted text-small">
                    <ScrapeStatus prometheus={target.prometheus} health={scrapeHealth[target.id]} />
                  </td>
                  {/* Buttons act on their own; a click here must not also open the editor. */}
                  <td style={{ textAlign: 'right', whiteSpace: 'nowrap', cursor: 'default' }} onClick={e => e.stopPropagation()}>
                    <button type="button" className="btn btn-secondary btn-sm" aria-label={`Test ${target.name}`}
                      onClick={() => handleTest(target)} disabled={testing === target.id}>
                      {testing === target.id ? 'Testing…' : 'Test connection'}
                    </button>{' '}
                    <button type="button" className="btn btn-secondary btn-sm" aria-label={`Edit ${target.name}`}
                      onClick={() => { setEditing(target); setNotice(null) }}>
                      Edit
                    </button>{' '}
                    <button type="button" className="btn btn-secondary btn-sm" aria-label={`Delete ${target.name}`}
                      onClick={() => handleDelete(target)} disabled={deleting === target.id}>
                      {deleting === target.id ? 'Deleting…' : 'Delete'}
                    </button>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
  )
}
