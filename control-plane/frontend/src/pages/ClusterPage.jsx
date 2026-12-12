import { useEffect, useRef, useState } from 'react'
import { listPods, getPodLogs, restartPod, createWorkerPool, scaleWorkerPool, releaseWorkerPool } from '../api.js'
import { useWorker } from '../context/WorkerContext.jsx'
import { workerZones } from '../lib/clusterUtils.js'

const GROUPS = [
  { label: 'Control Plane',  match: n => n.startsWith('omb-control-plane') },
  { label: 'Workers',        match: n => /^omb-worker-\d/.test(n) },
  { label: 'Runners',        match: n => n.startsWith('omb-run-') },
  { label: 'Infrastructure', match: () => true },
]

function groupPods(pods) {
  const buckets = GROUPS.map(g => ({ label: g.label, pods: [] }))
  for (const pod of pods) {
    const idx = GROUPS.findIndex(g => g.match(pod.name))
    buckets[idx === -1 ? buckets.length - 1 : idx].pods.push(pod)
  }
  return buckets.filter(b => b.pods.length > 0)
}

const PHASE_BADGE = {
  Running:   'running',
  Pending:   'pending',
  Succeeded: 'completed',
  Failed:    'failed',
  Unknown:   'pending',
}

const TAIL_OPTIONS = [100, 500, 1000, 2000]

function WorkerHealthDot({ healthy }) {
  if (healthy === null || healthy === undefined) return null
  return (
    <span
      title={healthy ? 'Worker HTTP reachable' : 'Worker HTTP unreachable — may be stuck'}
      style={{
        display: 'inline-block',
        width: 8,
        height: 8,
        borderRadius: '50%',
        background: healthy ? '#4ade80' : '#ef4444',
        marginRight: 6,
        flexShrink: 0,
        cursor: 'help',
      }}
    />
  )
}

const POOL_STATUS_BADGE = {
  ready:        'completed',
  in_use:       'running',
  provisioning: 'pending',
  tearing_down: 'pending',
  deleted:      'failed',
}

function WorkerPoolsTable({ pools, onRelease, releasing, onScale, scaling }) {
  const [scaleValues, setScaleValues] = useState({})

  if (!pools.length) return null

  return (
    <div className="card mt-20">
      <div className="card-header">
        <h3 style={{ margin: 0, fontSize: 14 }}>Worker Pools</h3>
      </div>
      <table className="data-table">
        <thead>
          <tr>
            <th>Name</th>
            <th>StatefulSet</th>
            <th className="num">Workers</th>
            <th>Status</th>
            <th>Claimed By</th>
            <th>Scale to</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {pools.map(pool => {
            const isDefault = pool.id === 'default'
            const canDelete = !isDefault && pool.status !== 'in_use' && pool.status !== 'deleted'
            const canScale  = pool.status !== 'in_use' && pool.status !== 'provisioning' && pool.status !== 'tearing_down'
            const scaleVal  = scaleValues[pool.id] ?? pool.replicas
            return (
              <tr key={pool.id}>
                <td style={{ fontWeight: 500 }}>
                  {pool.name}
                  {isDefault && (
                    <span style={{ fontSize: 10, color: 'var(--color-text-muted)', marginLeft: 6 }}>default</span>
                  )}
                </td>
                <td style={{ fontFamily: 'monospace', fontSize: 12 }}>{pool.statefulset_name}</td>
                <td className="num">{pool.replicas}</td>
                <td>
                  <span className={`badge badge-${POOL_STATUS_BADGE[pool.status] || 'pending'}`}>
                    {pool.status}
                  </span>
                </td>
                <td className="text-muted text-small">
                  {pool.claimed_by_run_id ? (
                    <a href={`/runs/${pool.claimed_by_run_id}`} style={{ color: 'var(--color-accent)' }}>
                      Run #{pool.claimed_by_run_id}
                    </a>
                  ) : '—'}
                </td>
                <td style={{ paddingTop: 4, paddingBottom: 4 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                    <input
                      type="number"
                      min={1} max={40}
                      value={scaleVal}
                      onChange={e => setScaleValues(prev => ({
                        ...prev,
                        [pool.id]: Math.max(1, Math.min(40, Number(e.target.value) || 1)),
                      }))}
                      disabled={!canScale || scaling === pool.id}
                      style={{
                        width: 52, height: 26, fontSize: 13, textAlign: 'center',
                        background: 'var(--color-surface)',
                        color: 'var(--color-text)',
                        border: '1px solid var(--color-border)',
                        borderRadius: 4,
                      }}
                    />
                    <button
                      className="btn btn-secondary btn-sm"
                      style={{ height: 26 }}
                      onClick={() => onScale(pool.id, scaleVal)}
                      disabled={!canScale || scaling === pool.id || scaleVal === pool.replicas}
                      title={!canScale ? `Cannot scale while ${pool.status}` : `Scale to ${scaleVal} workers`}
                    >
                      {scaling === pool.id ? '…' : 'Scale'}
                    </button>
                  </div>
                </td>
                <td style={{ textAlign: 'right', paddingRight: 8 }}>
                  {!isDefault && pool.status !== 'deleted' && (
                    <button
                      className="btn btn-secondary btn-sm"
                      onClick={() => onRelease(pool.id)}
                      disabled={!canDelete || releasing === pool.id}
                      title={
                        pool.status === 'in_use'
                          ? 'Cannot delete while a run is active'
                          : 'Delete pool and tear down StatefulSet'
                      }
                    >
                      {releasing === pool.id ? '…' : 'Delete'}
                    </button>
                  )}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

function CreatePoolForm({ onCreate, creating }) {
  const [newName, setNewName]         = useState('')
  const [newReplicas, setNewReplicas] = useState(2)
  const [createError, setCreateError] = useState(null)

  async function handleCreate(e) {
    e.preventDefault()
    if (!newName.trim()) return
    setCreateError(null)
    try {
      await onCreate(newName.trim(), newReplicas)
      setNewName('')
      setNewReplicas(2)
    } catch (err) {
      setCreateError(err.message)
    }
  }

  return (
    <div className="card mt-20" style={{ maxWidth: 480 }}>
      <div className="card-header">
        <h3 style={{ margin: 0, fontSize: 14 }}>Create Worker Pool</h3>
      </div>
      <div style={{ padding: '16px' }}>
        <form onSubmit={handleCreate} style={{ display: 'flex', gap: 12, alignItems: 'flex-end', flexWrap: 'wrap' }}>
          <div className="form-group" style={{ margin: 0, flex: '1 1 200px' }}>
            <label className="form-label">Pool name</label>
            <input
              className="form-input"
              placeholder="e.g. high-throughput"
              value={newName}
              onChange={e => setNewName(e.target.value)}
              disabled={creating}
            />
          </div>
          <div className="form-group" style={{ margin: 0, flex: '0 0 100px' }}>
            <label className="form-label">Workers</label>
            <input
              type="number"
              className="form-input"
              min={1} max={40}
              value={newReplicas}
              onChange={e => setNewReplicas(Math.max(1, Math.min(40, Number(e.target.value) || 1)))}
              disabled={creating}
            />
          </div>
          <button
            type="submit"
            className="btn btn-primary"
            style={{ marginBottom: 1 }}
            disabled={creating || !newName.trim()}
          >
            {creating ? '…' : 'Create Pool'}
          </button>
        </form>
        {createError && (
          <div className="alert alert-error mt-16">{createError}</div>
        )}
      </div>
    </div>
  )
}

export default function ClusterPage() {
  const [namespace, setNamespace]           = useState('')
  const [pods, setPods]                     = useState([])
  const [podsLoading, setPodsLoading]       = useState(true)
  const [podsError, setPodsError]           = useState(null)
  const [restartingPod, setRestartingPod]   = useState(null)
  const [selectedPod, setSelectedPod]       = useState(null)
  const [selectedContainer, setSelectedContainer] = useState('')
  const [tailLines, setTailLines]           = useState(500)
  const [logs, setLogs]                     = useState(null)
  const [logsLoading, setLogsLoading]       = useState(false)
  const [logsError, setLogsError]           = useState(null)
  const logEndRef = useRef(null)

  const { pools, refresh: refreshPools } = useWorker()
  const [releasingPool, setReleasingPool] = useState(null)
  const [scalingPool, setScalingPool]   = useState(null)
  const [creatingPool, setCreatingPool] = useState(false)

  async function handleCreatePool(name, replicas) {
    setCreatingPool(true)
    try {
      await createWorkerPool(name, replicas)
      await refreshPools()
    } finally {
      setCreatingPool(false)
    }
  }

  async function handleScalePool(poolId, replicas) {
    setScalingPool(poolId)
    try {
      await scaleWorkerPool(poolId, replicas)
      await refreshPools()
    } catch (err) {
      alert(`Failed to scale pool: ${err.message}`)
    } finally {
      setScalingPool(null)
    }
  }

  async function handleReleasePool(poolId, name) {
    if (!confirm(`Delete pool "${name}"? This will tear down its StatefulSet and Service immediately.`)) return
    setReleasingPool(poolId)
    try {
      await releaseWorkerPool(poolId)
      await refreshPools()
    } catch (err) {
      alert(`Failed to delete pool: ${err.message}`)
    } finally {
      setReleasingPool(null)
    }
  }

  async function fetchPods() {
    setPodsLoading(true)
    setPodsError(null)
    try {
      const data = await listPods()
      setNamespace(data.namespace)
      setPods(data.pods)
    } catch (e) {
      setPodsError(e.message)
    } finally {
      setPodsLoading(false)
    }
  }

  async function fetchLogs(podName, container, tail) {
    setLogsLoading(true)
    setLogsError(null)
    setLogs(null)
    try {
      const data = await getPodLogs(podName, container, tail)
      setLogs(data.lines)
    } catch (e) {
      setLogsError(e.message)
    } finally {
      setLogsLoading(false)
    }
  }

  useEffect(() => {
    fetchPods()
    const id = setInterval(fetchPods, 30_000)
    return () => clearInterval(id)
  }, [])

  useEffect(() => {
    if (logs !== null) logEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [logs])

  function selectPod(pod) {
    setSelectedPod(pod)
    const container = pod.containers[0] || ''
    setSelectedContainer(container)
    fetchLogs(pod.name, container, tailLines)
  }

  async function handleRestart(e, podName) {
    e.stopPropagation()
    if (!confirm(`Restart pod ${podName}? It will be deleted and recreated by its controller.`)) return
    setRestartingPod(podName)
    try {
      await restartPod(podName)
      await new Promise(r => setTimeout(r, 1500))
      await fetchPods()
    } catch (err) {
      alert(`Failed to restart ${podName}: ${err.message}`)
    } finally {
      setRestartingPod(null)
    }
  }

  function handleContainerChange(e) {
    const c = e.target.value
    setSelectedContainer(c)
    fetchLogs(selectedPod.name, c, tailLines)
  }

  function handleTailChange(e) {
    const t = Number(e.target.value)
    setTailLines(t)
    fetchLogs(selectedPod.name, selectedContainer, t)
  }

  const zones = workerZones(pods)

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Cluster</h1>
          {namespace && <div className="text-muted text-small">namespace: {namespace}</div>}
        </div>
        <button className="btn btn-secondary" onClick={fetchPods} disabled={podsLoading}>
          {podsLoading ? 'Refreshing…' : 'Refresh'}
        </button>
      </div>

      {podsError && <div className="alert alert-error">{podsError}</div>}

      {zones.length > 1 && (
        <div className="alert alert-warning">
          Workers are spread across {zones.length} zones ({zones.join(', ')}). Latency results will
          include cross-zone traffic. Set <code>worker_zone</code> in the Terraform tfvars to pin them to one zone.
        </div>
      )}

      <div className="card">
        <table className="data-table">
          <thead>
            <tr>
              <th>Name</th>
              <th>Phase</th>
              <th>Ready</th>
              <th className="num">Restarts</th>
              <th>Age</th>
              <th>Node</th>
              <th>Zone</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {podsLoading && pods.length === 0 ? (
              <tr><td colSpan={8} className="text-muted" style={{ textAlign: 'center', padding: '20px 0' }}>Loading pods…</td></tr>
            ) : pods.length === 0 ? (
              <tr><td colSpan={8} className="text-muted" style={{ textAlign: 'center', padding: '20px 0' }}>No pods found</td></tr>
            ) : groupPods(pods).map(group => (
              <>
                <tr key={`group-${group.label}`}>
                  <td colSpan={8} style={{
                    background: 'var(--color-surface)',
                    color: 'var(--color-text-muted)',
                    fontSize: 10,
                    fontWeight: 700,
                    letterSpacing: '0.08em',
                    textTransform: 'uppercase',
                    padding: '6px 12px',
                    borderTop: '1px solid var(--color-border)',
                  }}>
                    {group.label} <span style={{ fontWeight: 400, opacity: 0.6 }}>({group.pods.length})</span>
                  </td>
                </tr>
                {group.pods.map(pod => (
                  <tr
                    key={pod.name}
                    onClick={() => selectPod(pod)}
                    style={{
                      cursor: 'pointer',
                      background: selectedPod?.name === pod.name ? 'rgba(96,165,250,0.08)' : undefined,
                    }}
                  >
                    <td style={{ fontFamily: 'monospace', fontSize: 13 }}>
                      <div style={{ display: 'flex', alignItems: 'center' }}>
                        <WorkerHealthDot healthy={pod.worker_healthy} />
                        {pod.name}
                      </div>
                      {(pod.image_hash || pod.image_ref) && (
                        <div style={{ color: 'var(--color-text-muted)', fontSize: 10, marginTop: 1 }}>
                          {pod.image_hash ? `sha256:${pod.image_hash}` : pod.image_ref}
                        </div>
                      )}
                    </td>
                    <td><span className={`badge badge-${PHASE_BADGE[pod.phase] || 'pending'}`}>{pod.phase}</span></td>
                    <td>{pod.ready}</td>
                    <td className="num">{pod.restarts > 0 ? <span style={{ color: '#f59e0b' }}>{pod.restarts}</span> : pod.restarts}</td>
                    <td>{pod.age}</td>
                    <td className="text-muted text-small" style={{ fontFamily: 'monospace', fontSize: 11 }}>{pod.node}</td>
                    <td className="text-small" style={{ fontFamily: 'monospace', fontSize: 11 }}>{pod.zone || '—'}</td>
                    <td onClick={e => e.stopPropagation()} style={{ textAlign: 'right', paddingRight: 8 }}>
                      <button
                        className="btn btn-secondary btn-sm"
                        onClick={e => handleRestart(e, pod.name)}
                        disabled={restartingPod === pod.name}
                        title="Restart (delete + recreate)"
                      >
                        {restartingPod === pod.name ? '…' : '↺'}
                      </button>
                    </td>
                  </tr>
                ))}
              </>
            ))}
          </tbody>
        </table>
      </div>

      {pools !== null && (
        <>
          <WorkerPoolsTable
            pools={pools}
            onRelease={(id) => {
              const pool = pools.find(p => p.id === id)
              handleReleasePool(id, pool?.name || id)
            }}
            releasing={releasingPool}
            onScale={handleScalePool}
            scaling={scalingPool}
          />
          <CreatePoolForm onCreate={handleCreatePool} creating={creatingPool} />
        </>
      )}

      {selectedPod && (
        <div className="card mt-20">
          <div className="card-header">
            <h3 style={{ fontFamily: 'monospace' }}>{selectedPod.name}</h3>
            <div className="flex items-center gap-8">
              {selectedPod.containers.length > 1 && (
                <select
                  value={selectedContainer}
                  onChange={handleContainerChange}
                  style={{ background: 'var(--color-surface)', color: 'var(--color-text)', border: '1px solid var(--color-border)', borderRadius: 4, padding: '2px 6px', fontSize: 12 }}
                >
                  {selectedPod.containers.map(c => <option key={c} value={c}>{c}</option>)}
                </select>
              )}
              <select
                value={tailLines}
                onChange={handleTailChange}
                style={{ background: 'var(--color-surface)', color: 'var(--color-text)', border: '1px solid var(--color-border)', borderRadius: 4, padding: '2px 6px', fontSize: 12 }}
              >
                {TAIL_OPTIONS.map(n => <option key={n} value={n}>{n} lines</option>)}
              </select>
              <button
                className="btn btn-secondary btn-sm"
                onClick={() => fetchLogs(selectedPod.name, selectedContainer, tailLines)}
                disabled={logsLoading}
              >
                {logsLoading ? 'Loading…' : 'Refresh'}
              </button>
            </div>
          </div>
          <div className="card-body" style={{ padding: 0 }}>
            {logsError && (
              <div className="alert alert-error" style={{ margin: '12px 16px' }}>{logsError}</div>
            )}
            <div className="log-viewer">
              {logsLoading
                ? 'Loading logs…'
                : logs === null
                  ? ''
                  : logs.length === 0
                    ? '(no log output)'
                    : logs.join('\n')}
              <div ref={logEndRef} />
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
