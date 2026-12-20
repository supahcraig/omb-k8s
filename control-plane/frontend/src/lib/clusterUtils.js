// Distinct availability zones the benchmark workers are running in, sorted.
// More than one means benchmark traffic crosses zones for some workers.
export function workerZones(pods) {
  const zones = new Set()
  for (const pod of pods) {
    if (pod.zone && pod.name.startsWith('omb-worker-')) zones.add(pod.zone)
  }
  return [...zones].sort()
}

// Distinct zones of one pool's workers ({statefulset_name}-0 .. -{replicas-1}),
// sorted. Empty (unknown) when any of them has no known zone, as the control
// plane records it for a run: a partial answer could claim one zone wrongly.
export function poolWorkerZones(pods, pool) {
  if (!pool || !pool.statefulset_name || !(pool.replicas > 0)) return []
  const zoneOf = new Map(pods.map(p => [p.name, p.zone]))
  const zones = new Set()
  for (let i = 0; i < pool.replicas; i++) {
    const zone = zoneOf.get(`${pool.statefulset_name}-${i}`)
    if (!zone) return []
    zones.add(zone)
  }
  return [...zones].sort()
}
