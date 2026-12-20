const BASE = '/api'

async function request(method, path, body) {
  const opts = { method, headers: {} }
  if (body !== undefined) {
    opts.headers['Content-Type'] = 'application/json'
    opts.body = JSON.stringify(body)
  }
  const res = await fetch(`${BASE}${path}`, opts)
  if (res.status === 204) return null
  if (!res.ok) {
    const text = await res.text()
    let message = text
    try { message = JSON.parse(text).detail || text } catch { /* use raw text */ }
    const err = new Error(message)
    err.status = res.status
    throw err
  }
  return res.json()
}

// Workers
export const getWorkerStatus = () => request('GET', '/workers/status')
export const scaleWorkers = (replicas) => request('POST', '/workers/scale', { replicas })
export const getWorkerResources = () => request('GET', '/workers/resources')

// Settings: benchmark behaviour and the cluster manager address (clusters live under Targets)
export const getSettings = () => request('GET', '/settings')
export const updateSettings = (body) => request('PUT', '/settings', body)
// { cloud, region, vpc_id, caller_cidrs }: this install's network; empty values mean unknown.
export const getNetwork = () => request('GET', '/settings/network')
// Tests the address as typed (not saved). Always resolves with { success, message, steps, ... }.
export const testClusterManager = (address) => request('POST', '/settings/cluster-manager/test', { address })

// What this install is. Today: { build: { version, commit, built } }, the image's own build.
export const getMeta = () => request('GET', '/meta')

// Targets — the clusters that can be benchmarked
export const listTargets = () => request('GET', '/targets')
export const createTarget = (body) => request('POST', '/targets', body)
export const updateTarget = (id, body) => request('PUT', `/targets/${id}`, body)
export const deleteTarget = (id) => request('DELETE', `/targets/${id}`)
// { available, targets: { <id>: { state, up, down, error } } }: is Prometheus really scraping each target.
export const getScrapeHealth = () => request('GET', '/targets/scrape-health')
export const testTargetConnection = (id) => request('POST', `/targets/${id}/test-connection`)
// Unsaved form settings: body is { cluster, target_id }, target_id null for a new target.
export const testClusterConnection = (body) => request('POST', '/targets/test-connection', body)
// Import from the cluster manager. Each cluster: { id, name, state, running, zones, imported_as }.
export const listImportableClusters = () => request('GET', '/targets/import/clusters')
// An unsaved target filled in from one cluster, including its source.
export const getImportDraft = (clusterId) => request('GET', `/targets/import/clusters/${encodeURIComponent(clusterId)}/draft`)
// { refreshed, message, changes: [{ field, before, after }], notes, target }. Saves straight away.
export const refreshTarget = (id) => request('POST', `/targets/${id}/refresh`)

// Workloads
export const listWorkloads = () => request('GET', '/workloads')
export const createWorkload = (body) => request('POST', '/workloads', body)
export const updateWorkload = (id, body) => request('PUT', `/workloads/${id}`, body)
export const deleteWorkload = (id) => request('DELETE', `/workloads/${id}`)

// Drivers
export const listDrivers = () => request('GET', '/drivers')
export const createDriver = (body) => request('POST', '/drivers', body)
export const updateDriver = (id, body) => request('PUT', `/drivers/${id}`, body)
export const deleteDriver = (id) => request('DELETE', `/drivers/${id}`)

// Runs
export const listRuns = () => request('GET', '/runs')
export const getRun = (id) => request('GET', `/runs/${id}`)
export const createRun = (body) => request('POST', '/runs', body)
export const cancelRun = (id) => request('DELETE', `/runs/${id}`)
export const getRunResults = (runId) => request('GET', `/runs/${runId}/results`)
export const getTimelineRuns = () => request('GET', '/runs/timeline')
export const getConcurrentRuns = (runId) => request('GET', `/runs/${runId}/concurrent`)

// Worker pools
export const listWorkerPools = () => request('GET', '/worker-pools')
export const createWorkerPool = (name, replicas) => request('POST', '/worker-pools', { name, replicas })
export const scaleWorkerPool = (poolId, replicas) => request('PATCH', `/worker-pools/${encodeURIComponent(poolId)}/scale`, { replicas })
export const releaseWorkerPool = (poolId) => request('POST', `/worker-pools/${encodeURIComponent(poolId)}/release`)

// Sweeps
export const listSweeps = () => request('GET', '/sweeps')
export const getSweep = (id) => request('GET', `/sweeps/${id}`)
export const getSweepRuns = (id) => request('GET', `/sweeps/${id}/runs`)
export const createSweep = (body) => request('POST', '/sweeps', body)
export const cancelSweep = (id) => request('DELETE', `/sweeps/${id}`)
export const getSweepVisualizationData = (id) => request('GET', `/sweeps/${id}/visualization-data`)

// Prometheus samples
export const getPrometheusSamples = (runId) => request('GET', `/prometheus/runs/${runId}`)

// Cluster / k8s
export const listPods    = ()                              => request('GET', '/cluster/pods')
export const restartPod  = (name)                         => request('DELETE', `/cluster/pods/${encodeURIComponent(name)}`)
export const getPodLogs  = (name, container, tail = 500)  => {
  const params = new URLSearchParams({ tail })
  if (container) params.set('container', container)
  return request('GET', `/cluster/pods/${encodeURIComponent(name)}/logs?${params}`)
}

// Grafana
export const getGrafanaUrl = () => request('GET', '/grafana/url')
