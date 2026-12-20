import { runZones } from '../lib/runZones.js'

// Where a run's workers were and where its cluster was, as recorded when the
// run started. A label only: nothing is broken down by zone.

const KIND_CLASS = {
  'same-zone': 'zone-ok',
  'one-of-cluster-zones': 'zone-ok',
  outside: 'zone-cross',
  spread: 'zone-cross',
  unknown: 'zone-unknown',
}

function list(zones) {
  return zones && zones.length ? zones.join(', ') : 'unknown'
}

export default function RunZones({ run }) {
  const z = runZones(run.target_zones, run.worker_zones)
  return (
    <div className="run-zones">
      <div className={`run-zones-summary ${KIND_CLASS[z.kind]}`}>{z.summary}</div>
      <div className="run-zones-detail text-small">
        <span className="text-muted">Workers</span><span>{list(run.worker_zones)}</span>
        <span className="text-muted">Cluster</span><span>{list(run.target_zones)}</span>
      </div>
    </div>
  )
}

export function ZoneTag({ run }) {
  const z = runZones(run.target_zones, run.worker_zones)
  return <span className={`zone-tag ${KIND_CLASS[z.kind]}`} title={z.summary}>{z.short}</span>
}
