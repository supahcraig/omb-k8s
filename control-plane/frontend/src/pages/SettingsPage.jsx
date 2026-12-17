import { Link } from 'react-router-dom'

// Install-wide settings. Cluster connectivity and Prometheus scrape config
// used to live here; they now belong to each benchmark target.
export default function SettingsPage() {
  return (
    <div>
      <div className="page-header">
        <h1 className="page-title">Settings</h1>
      </div>

      <div className="card" style={{ maxWidth: 640 }}>
        <div className="card-body">
          <h3 style={{ marginTop: 0 }}>Benchmark behaviour</h3>
          <p className="text-muted" style={{ marginBottom: 0 }}>
            There is nothing to configure here yet. Cluster connectivity and Prometheus scrape
            settings are now set per cluster on the{' '}
            <Link to="/targets" style={{ color: 'var(--color-primary)' }}>Targets</Link> page.
          </p>
        </div>
      </div>
    </div>
  )
}
