// One label for where a run's workers were compared with its cluster. Both
// lists are the snapshots the control plane took when the run started
// (target_zones, worker_zones); null or empty is unknown, as on runs from
// before they were recorded. A label only: no metric is broken down by zone.

const CROSS_ZONE = 'Latency results will include cross-zone traffic.'

function known(zones) {
  return Array.isArray(zones) && zones.length > 0
}

export function runZones(targetZones, workerZones) {
  if (!known(targetZones) || !known(workerZones)) {
    return { kind: 'unknown', summary: 'Zones unknown', short: 'unknown' }
  }
  if (workerZones.length > 1) {
    return {
      kind: 'spread',
      summary: `Workers spread over ${workerZones.length} zones (${workerZones.join(', ')})`,
      short: 'workers spread',
    }
  }
  const [zone] = workerZones
  if (!targetZones.includes(zone)) {
    return {
      kind: 'outside',
      summary: `Workers in a zone the cluster is not in (workers ${zone}, cluster ${targetZones.join(', ')})`,
      short: 'other zone',
    }
  }
  if (targetZones.length === 1) {
    return { kind: 'same-zone', summary: `Workers and cluster in the same zone (${zone})`, short: 'same zone' }
  }
  return {
    kind: 'one-of-cluster-zones',
    summary: `Workers in one of the cluster's ${targetZones.length} zones (${zone})`,
    short: `1 of ${targetZones.length} zones`,
  }
}

// The one informational line New Run shows before a run, or null. Spread
// workers use the Cluster page's wording.
export function crossZoneNote(targetZones, workerZones) {
  const { kind } = runZones(targetZones, workerZones)
  if (kind === 'spread') {
    return `Workers are spread across ${workerZones.length} zones (${workerZones.join(', ')}). ${CROSS_ZONE}`
  }
  if (kind === 'outside') {
    return `Workers are in ${workerZones[0]}, a zone the cluster is not in (${targetZones.join(', ')}). ${CROSS_ZONE}`
  }
  return null
}
