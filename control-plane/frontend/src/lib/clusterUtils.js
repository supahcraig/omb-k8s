// Distinct availability zones the benchmark workers are running in, sorted.
// More than one means benchmark traffic crosses zones for some workers.
export function workerZones(pods) {
  const zones = new Set()
  for (const pod of pods) {
    if (pod.zone && pod.name.startsWith('omb-worker-')) zones.add(pod.zone)
  }
  return [...zones].sort()
}
