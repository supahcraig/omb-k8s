import { useState } from 'react'
import { createTarget, updateTarget, deleteTarget, testTargetConnection, testClusterConnection } from '../api.js'
import { useSettings } from '../context/SettingsContext.jsx'
import TargetForm from '../components/TargetForm.jsx'
import { formatZones } from '../lib/targetUtils.js'

function metricsSummary(prometheus) {
  if (prometheus?.scrape_yaml) return 'Scrape YAML'
  const n = prometheus?.scrape_targets?.length || 0
  return n ? `${n} scrape target${n !== 1 ? 's' : ''}` : '—'
}

export default function TargetsPage() {
  const { targets, loadError, reload } = useSettings()
  // null = list only, 'new' = add form, otherwise the target being edited
  const [editing, setEditing] = useState(null)
  const [notice, setNotice] = useState(null)        // { type, text }
  const [testing, setTesting] = useState(null)      // target id being tested
  const [testResults, setTestResults] = useState({}) // id -> { success, message }
  const [deleting, setDeleting] = useState(null)

  async function handleSave(body) {
    if (editing === 'new') {
      const created = await createTarget(body)
      setNotice({ type: 'success', text: `Target "${created.name}" added.` })
    } else {
      const updated = await updateTarget(editing.id, body)
      setNotice({ type: 'success', text: `Target "${updated.name}" saved.` })
      setTestResults(prev => { const next = { ...prev }; delete next[editing.id]; return next })
    }
    setEditing(null)
    await reload()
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
                        <span>{result.message}</span>
                      </div>
                    )}
                  </td>
                  <td>{formatZones(target.zones)}</td>
                  <td className="text-muted text-small">{metricsSummary(target.prometheus)}</td>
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
