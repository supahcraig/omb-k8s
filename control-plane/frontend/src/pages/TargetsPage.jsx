import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  createTarget, updateTarget, deleteTarget, testTargetConnection, testClusterConnection, getScrapeHealth,
  getSettings, listImportableClusters, getImportDraft, refreshTarget,
} from '../api.js'
import { useSettings } from '../context/SettingsContext.jsx'
import TargetForm, { RefreshResult } from '../components/TargetForm.jsx'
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

// SQLite datetimes are naive UTC.
function formatTime(ts) {
  if (!ts) return 'never'
  return new Date(/[zZ]|[+-]\d\d:\d\d$/.test(ts) ? ts : ts + 'Z').toLocaleString()
}

// The cluster manager's clusters. Running ones can be imported; the rest are
// shown with their state.
function ImportPanel({ state, onChoose, onClose, choosing }) {
  return (
    <div className="card mb-20" style={{ maxWidth: 760 }}>
      <div className="card-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <h3 style={{ margin: 0 }}>Import from cluster manager</h3>
        <button type="button" className="btn btn-secondary btn-sm" onClick={onClose}>Close</button>
      </div>
      <div className="card-body">
        {state.loading && <div className="text-muted">Loading the cluster manager's clusters…</div>}
        {state.noAddress && (
          <p>
            Set the Cluster manager address in <Link to="/settings" style={{ color: 'var(--color-primary)' }}>Settings</Link> first.
            It is shown in the cluster manager, Settings, API callers.
          </p>
        )}
        {state.error && <div className="alert alert-error">{state.error}</div>}
        {state.clusters && state.clusters.length === 0 && (
          <div className="text-muted">The cluster manager has no clusters.</div>
        )}
        {state.clusters && state.clusters.length > 0 && (
          <ul style={{ listStyle: 'none', padding: 0, margin: 0 }}>
            {state.clusters.map(c => (
              <li key={c.id} style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '6px 0', opacity: c.running ? 1 : 0.6 }}>
                <span data-cluster-name="" style={{ fontWeight: 600, minWidth: 160 }}>{c.name}</span>
                <span className="text-small text-muted" style={{ flex: 1 }}>
                  {c.state}{c.zones?.length ? ` · ${c.zones.join(', ')}` : ''}
                  {c.imported_as && ` · imported as ${c.imported_as.name}`}
                </span>
                <button type="button" className="btn btn-secondary btn-sm" aria-label={`Import ${c.name}`}
                  disabled={!c.running || choosing !== null} onClick={() => onChoose(c)}
                  title={c.running ? undefined : `Only a running cluster can be imported; this one is ${c.state}.`}>
                  {choosing === c.id ? 'Loading…' : 'Import'}
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  )
}

export default function TargetsPage() {
  const { targets, loadError, reload } = useSettings()
  // null = list only, 'new' = add form, otherwise the target being edited
  const [editing, setEditing] = useState(null)
  const [notice, setNotice] = useState(null)        // { type, text }
  const [testing, setTesting] = useState(null)      // target id being tested
  const [testResults, setTestResults] = useState({}) // id -> { success, message }
  const [deleting, setDeleting] = useState(null)
  const [scrapeHealth, setScrapeHealth] = useState({}) // target id -> { state, up, down, error }
  // An unsaved draft from the cluster manager, shown in the add form.
  const [draft, setDraft] = useState(null)
  // Bumped to remount the form: its sections read `initial` only when they mount.
  const [formKey, setFormKey] = useState(0)
  const [formRefreshResult, setFormRefreshResult] = useState(null)
  const [importState, setImportState] = useState(null) // null = closed
  const [choosing, setChoosing] = useState(null)       // cluster id whose draft is loading
  const [refreshing, setRefreshing] = useState(null)   // target id being refreshed
  const [refreshResults, setRefreshResults] = useState({}) // id -> refresh result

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

  function openForm(target) {
    setEditing(target)
    setDraft(null)
    setFormRefreshResult(null)
    setFormKey(k => k + 1)
    setNotice(null)
  }

  async function openImport() {
    setNotice(null)
    setImportState({ loading: true })
    try {
      const settings = await getSettings()
      if (!settings?.cluster_manager_address) { setImportState({ noAddress: true }); return }
      setImportState({ clusters: await listImportableClusters() })
    } catch (e) {
      setImportState({ error: e.message })
    }
  }

  async function chooseCluster(cluster) {
    setChoosing(cluster.id)
    try {
      const next = await getImportDraft(cluster.id)
      setImportState(null)
      setEditing('new')
      setDraft(next)
      setFormRefreshResult(null)
      setFormKey(k => k + 1)
    } catch (e) {
      setImportState(prev => ({ ...prev, error: e.message }))
    } finally {
      setChoosing(null)
    }
  }

  async function handleRowRefresh(target) {
    setRefreshing(target.id)
    try {
      const result = await refreshTarget(target.id)
      setRefreshResults(prev => ({ ...prev, [target.id]: result }))
      if (result.refreshed) { await reload(); loadScrapeHealth() }
    } catch (e) {
      setRefreshResults(prev => ({ ...prev, [target.id]: { refreshed: false, message: e.message } }))
    } finally {
      setRefreshing(null)
    }
  }

  // From the edit form: the refresh saves, so the form is reopened on the result.
  async function handleFormRefresh() {
    const result = await refreshTarget(editing.id)
    setEditing(result.target)
    setFormRefreshResult(result)
    setFormKey(k => k + 1)
    if (result.refreshed) { await reload(); loadScrapeHealth() }
  }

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
    setDraft(null)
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
        <div className="flex gap-8">
          {importState === null && (
            <button type="button" className="btn btn-secondary" onClick={openImport}>
              Import from cluster manager
            </button>
          )}
          {editing === null && (
            <button type="button" className="btn btn-primary" onClick={() => openForm('new')}>
              Add target
            </button>
          )}
        </div>
      </div>

      {loadError && <div className="alert alert-error">Failed to load targets: {loadError}</div>}
      {notice && <div className={`alert alert-${notice.type}`}>{notice.text}</div>}

      {importState !== null && (
        <ImportPanel state={importState} choosing={choosing} onChoose={chooseCluster} onClose={() => setImportState(null)} />
      )}

      {editing !== null && (
        <div className="card mb-20" style={{ maxWidth: 760 }}>
          <div className="card-header">
            <h3 style={{ margin: 0 }}>
              {editing !== 'new' ? `Edit ${editing.name}` : draft ? `Import ${draft.source?.cluster_name || draft.name}` : 'Add target'}
            </h3>
          </div>
          <div className="card-body">
            {draft && editing === 'new' && (
              <div className="alert alert-info" style={{ marginBottom: 16 }}>
                Filled in from the cluster manager and not saved yet. Review it, test the connection, then save.
              </div>
            )}
            <TargetForm
              key={formKey}
              initial={editing === 'new' ? draft : editing}
              onSave={handleSave}
              onTest={cluster => testClusterConnection({ cluster, target_id: editing === 'new' ? null : editing.id })}
              onCancel={() => { setEditing(null); setDraft(null) }}
              onRefresh={editing !== 'new' && editing.source ? handleFormRefresh : undefined}
              refreshResult={formRefreshResult}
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
              const refreshResult = refreshResults[target.id]
              return (
                <tr key={target.id} style={{ cursor: 'pointer' }} title={`Edit ${target.name}`}
                  onClick={() => openForm(target)}>
                  <td>
                    <div style={{ fontWeight: 600 }}>{target.name}</div>
                    {target.source && (
                      <div className="text-small text-muted">
                        From the cluster manager ({target.source.cluster_name}), refreshed {formatTime(target.source.refreshed_at)}
                      </div>
                    )}
                  </td>
                  <td style={{ fontFamily: 'monospace', fontSize: 12 }}>
                    <span>{target.cluster.bootstrap_servers}</span>
                    {refreshResult && <div style={{ fontFamily: 'inherit' }}><RefreshResult result={refreshResult} /></div>}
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
                    {target.source && (
                      <>
                        <button type="button" className="btn btn-secondary btn-sm" aria-label={`Refresh ${target.name}`}
                          title="Fetch this cluster's seed brokers, scrape targets and zones from the cluster manager again"
                          onClick={() => handleRowRefresh(target)} disabled={refreshing === target.id}>
                          {refreshing === target.id ? 'Refreshing…' : 'Refresh'}
                        </button>{' '}
                      </>
                    )}
                    <button type="button" className="btn btn-secondary btn-sm" aria-label={`Edit ${target.name}`}
                      onClick={() => openForm(target)}>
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
