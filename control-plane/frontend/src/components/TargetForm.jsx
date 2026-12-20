import { useEffect, useRef, useState } from 'react'
import { addBrokers } from '../lib/brokerListUtils.js'
import { parseZones } from '../lib/targetUtils.js'

// The form for one benchmark target: name, zones, cluster connectivity and
// Prometheus scrape config. The cluster and Prometheus sections were moved
// here from the Settings page; each reports its current config to the parent
// through onChange, and the parent saves the target as a whole.

export function ChipInput({ values, onChange, placeholder }) {
  const [inputVal, setInputVal] = useState('')

  function commit(raw) {
    const next = addBrokers(values, raw)
    if (next.length !== values.length) onChange(next)
    setInputVal('')
  }

  // A pasted list ("a:9092,b:9092,c:9092") becomes one chip per broker.
  function handlePaste(e) {
    const pasted = e.clipboardData.getData('text')
    if (!/[\s,]/.test(pasted.trim())) return
    e.preventDefault()
    commit(inputVal + pasted)
  }

  function handleKeyDown(e) {
    if (e.key === 'Enter' || e.key === ',') { e.preventDefault(); commit(inputVal) }
    else if (e.key === 'Backspace' && inputVal === '') onChange(values.slice(0, -1))
  }

  return (
    <div className="chip-input" onClick={e => e.currentTarget.querySelector('input')?.focus()}>
      {values.map((v, i) => (
        <span key={i} className="chip-value">
          {v}
          <button type="button" className="chip-remove"
            onClick={() => onChange(values.filter((_, j) => j !== i))}>×</button>
        </span>
      ))}
      <input
        className="chip-input-field"
        value={inputVal}
        onChange={e => setInputVal(e.target.value)}
        onKeyDown={handleKeyDown}
        onPaste={handlePaste}
        onBlur={() => commit(inputVal)}
        placeholder={values.length === 0 ? (placeholder || 'hostname:9092, press Enter') : ''}
      />
    </div>
  )
}

function PasswordField({ label, hint, hasSaved, value, onChange }) {
  const [changing, setChanging] = useState(!hasSaved)

  useEffect(() => {
    if (hasSaved) setChanging(false)
  }, [hasSaved])

  if (!changing) {
    return (
      <div className="form-group">
        <label className="form-label">{label}</label>
        <div className="password-display">
          <span className="password-dots">••••••••</span>
          <button type="button" className="btn btn-sm btn-secondary" onClick={() => {
            onChange('')
            setChanging(true)
          }}>
            Change
          </button>
        </div>
        {hint && <span className="form-hint">{hint}</span>}
      </div>
    )
  }

  return (
    <div className="form-group">
      <label className="form-label">{label}</label>
      <input
        type="password"
        className="form-input"
        value={value}
        onChange={e => onChange(e.target.value)}
        autoFocus
      />
      {hint && <span className="form-hint">{hint}</span>}
    </div>
  )
}

function Toggle({ checked, onChange, label }) {
  return (
    <div className="toggle-row">
      <label className="toggle">
        <input type="checkbox" checked={checked} onChange={e => onChange(e.target.checked)} />
        <span className="toggle-slider" />
      </label>
      <span className="toggle-label">{label}</span>
    </div>
  )
}

// ── Cluster connectivity ─────────────────────────────────────────────────────

export function ClusterSection({ initial, onChange }) {
  const initBrokers = (initial?.bootstrap_servers || '')
    .split(',').map(s => s.trim()).filter(Boolean)

  const [brokers, setBrokers] = useState(initBrokers)
  const [tlsEnabled, setTlsEnabled] = useState(initial?.tls_enabled ?? false)
  const [tlsSkipVerify, setTlsSkipVerify] = useState(initial?.tls_skip_verify ?? false)
  const [tlsCaCert, setTlsCaCert] = useState(initial?.tls_ca_cert || '')
  const [saslEnabled, setSaslEnabled] = useState(initial?.sasl_enabled ?? false)
  const [saslMechanism, setSaslMechanism] = useState(initial?.sasl_mechanism || 'SCRAM-SHA-256')
  const [username, setUsername] = useState(initial?.sasl_username || '')
  const [password, setPassword] = useState('')
  const [passwordChanged, setPasswordChanged] = useState(false)

  const hasSavedPassword = !!initial?.sasl_password && !passwordChanged

  function buildConfig() {
    return {
      mode: 'self-hosted',
      bootstrap_servers: brokers.join(','),
      tls_enabled: tlsEnabled,
      tls_skip_verify: tlsSkipVerify,
      tls_ca_cert: tlsEnabled && tlsCaCert.trim() ? tlsCaCert.trim() : null,
      sasl_enabled: saslEnabled,
      sasl_mechanism: saslEnabled ? saslMechanism : null,
      sasl_username: saslEnabled ? username : null,
      sasl_password: saslEnabled && passwordChanged ? password : null,
    }
  }

  useEffect(() => {
    onChange(buildConfig())
  }, [brokers, tlsEnabled, tlsSkipVerify, tlsCaCert, saslEnabled, saslMechanism, username, password, passwordChanged])

  return (
    <div>
      <div className="form-group">
        <label className="form-label">Seed Brokers</label>
        <ChipInput
          values={brokers}
          onChange={setBrokers}
          placeholder="hostname:9092 — press Enter or comma to add"
        />
        <span className="form-hint">Type an address and press Enter, or paste a comma-separated list.</span>
      </div>

      <Toggle checked={tlsEnabled} onChange={setTlsEnabled} label="TLS" />
      {tlsEnabled && (
        <div className="mt-8 ml-16">
          <Toggle checked={tlsSkipVerify} onChange={setTlsSkipVerify} label="Skip TLS verification (self-signed certs)" />
          <div className="form-group mt-8">
            <label className="form-label">CA Certificate (PEM)</label>
            <textarea
              className="form-input"
              rows={6}
              placeholder="-----BEGIN CERTIFICATE-----&#10;...&#10;-----END CERTIFICATE-----"
              value={tlsCaCert}
              onChange={e => setTlsCaCert(e.target.value)}
              style={{ fontFamily: 'monospace', fontSize: '12px' }}
            />
            <span className="form-hint">Paste the CA cert PEM. Leave blank to use system trust store.</span>
          </div>
        </div>
      )}
      <div className="mt-12">
        <Toggle checked={saslEnabled} onChange={setSaslEnabled} label="SASL" />
      </div>

      {saslEnabled && (
        <div className="mt-16">
          <div className="form-group">
            <label className="form-label">SASL Mechanism</label>
            <select className="form-select" value={saslMechanism} onChange={e => setSaslMechanism(e.target.value)}>
              <option value="SCRAM-SHA-256">SCRAM-SHA-256</option>
              <option value="SCRAM-SHA-512">SCRAM-SHA-512</option>
              <option value="PLAIN">PLAIN</option>
            </select>
          </div>
          <div className="form-group">
            <label className="form-label">Username</label>
            <input className="form-input" value={username} onChange={e => setUsername(e.target.value)} />
          </div>
          <PasswordField
            label="Password"
            hasSaved={hasSavedPassword}
            value={password}
            onChange={v => { setPassword(v); setPasswordChanged(true) }}
          />
        </div>
      )}
    </div>
  )
}

// ── Prometheus Tab ────────────────────────────────────────────────────────────

// ── Prometheus ────────────────────────────────────────────────────────────────

export function PrometheusSection({ initial, onChange }) {
  const [scrapeTargets, setScrapeTargets] = useState(
    Array.isArray(initial?.scrape_targets)
      ? initial.scrape_targets.join(',')
      : (initial?.scrape_targets || '')
  )
  const [scrapeYaml, setScrapeYaml] = useState(initial?.scrape_yaml || '')

  function buildConfig() {
    if (scrapeYaml.trim()) {
      return { mode: 'byoc', scrape_yaml: scrapeYaml.trim(), scrape_targets: null }
    }
    return {
      mode: 'self-hosted',
      scrape_yaml: null,
      scrape_targets: scrapeTargets
        ? scrapeTargets.split(',').map(s => s.trim()).filter(Boolean)
        : null,
    }
  }

  useEffect(() => {
    onChange(buildConfig())
  }, [scrapeTargets, scrapeYaml])

  return (
    <div>
      <div className="alert alert-info" style={{ marginBottom: 16 }}>
        Brokers are scraped into the in-cluster Prometheus with the label <code>omb_target</code> set to this target's name, which the Grafana dashboard filters on. Leave both fields empty to skip broker metrics.
      </div>
      <div className="form-group">
        <label className="form-label" htmlFor="target-scrape-targets">Scrape Targets <span style={{ fontWeight: 400, color: 'var(--color-text-muted)' }}>(self-hosted)</span></label>
        <input
          id="target-scrape-targets"
          className="form-input"
          value={scrapeTargets}
          onChange={e => setScrapeTargets(e.target.value)}
          placeholder="broker-1:9644,broker-2:9644,broker-3:9644"
        />
        <span className="form-hint">Broker <code>host:port</code> on the Redpanda metrics port (default 9644), comma-separated. Not a URL. Ignored when the YAML below is filled in.</span>
      </div>
      <div className="form-group">
        <label className="form-label" htmlFor="target-scrape-yaml">Scrape Config YAML <span style={{ fontWeight: 400, color: 'var(--color-text-muted)' }}>(BYOC — overrides targets above)</span></label>
        <textarea
          id="target-scrape-yaml"
          className="form-input"
          rows={8}
          style={{ fontFamily: 'monospace', fontSize: 12 }}
          value={scrapeYaml}
          onChange={e => setScrapeYaml(e.target.value)}
          placeholder={'job_name: redpanda\nstatic_configs:\n  - targets: [\'broker:9644\']\nbasic_auth:\n  username: prometheus\n  password: secret'}
        />
        <span className="form-hint">Full Prometheus scrape job YAML with auth. The job name must not be used by another target.</span>
      </div>
    </div>
  )
}

// ── Refresh result ───────────────────────────────────────────────────────────

const CHANGE_LABELS = { bootstrap_servers: 'Seed brokers', scrape_targets: 'Scrape targets', zones: 'Zones' }

function formatValue(value) {
  if (Array.isArray(value)) return value.length ? value.join(', ') : '—'
  return value || '—'
}

// What a refresh from the cluster manager changed, or why it changed nothing.
export function RefreshResult({ result }) {
  if (!result) return null
  return (
    <div className={`test-result ${result.refreshed ? 'success' : 'error'}`} style={{ fontFamily: 'inherit', display: 'block' }}>
      <div>{result.refreshed ? '✓' : '✗'} {result.message}</div>
      {(result.changes || []).map(c => (
        <div key={c.field} className="text-small" style={{ fontFamily: 'monospace' }}>
          {CHANGE_LABELS[c.field] || c.field}: {formatValue(c.before)} → {formatValue(c.after)}
        </div>
      ))}
      {(result.notes || []).map(note => (
        <div key={note} className="text-small text-muted">{note}</div>
      ))}
    </div>
  )
}

// ── Target form ───────────────────────────────────────────────────────────────

// host:port, as Prometheus static_configs wants it: no scheme, no path.
const SCRAPE_TARGET = /^[^\s/:]+:\d+$/

function hasScrapeConfig(prometheus) {
  return !!(prometheus?.scrape_yaml || prometheus?.scrape_targets?.length)
}

// initial: a saved target, an unsaved draft from the cluster manager, or null.
// onRefresh: given for a saved imported target; the parent refreshes, then
// remounts this form with the refreshed target and passes refreshResult.
export default function TargetForm({ initial, onSave, onTest, onCancel, onRefresh, refreshResult }) {
  const [name, setName] = useState(initial?.name || '')
  const [zones, setZones] = useState((initial?.zones || []).join(', '))
  const [cluster, setCluster] = useState(null)
  const [prometheus, setPrometheus] = useState(null)
  const [activeTab, setActiveTab] = useState('cluster')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState(null)
  const [testing, setTesting] = useState(false)
  const [testResult, setTestResult] = useState(null) // { success, message }
  const [refreshing, setRefreshing] = useState(false)
  const testedRef = useRef(null)                     // the cluster settings that result is for

  // Tests what is in the form right now, saved or not.
  async function handleTest() {
    if (!cluster?.bootstrap_servers) { setError('Add at least one seed broker.'); setActiveTab('cluster'); return }
    setTesting(true)
    setError(null)
    setTestResult(null)
    testedRef.current = JSON.stringify(cluster)
    try {
      setTestResult(await onTest(cluster))
    } catch (e) {
      setTestResult({ success: false, message: e.message })
    } finally {
      setTesting(false)
    }
  }

  // A result describes the settings that were tested; drop it once they change.
  function handleClusterChange(next) {
    const json = JSON.stringify(next)
    if (testedRef.current !== null && testedRef.current !== json) setTestResult(null)
    setCluster(next)
  }

  async function handleRefresh() {
    setRefreshing(true)
    setError(null)
    try {
      await onRefresh()
    } catch (e) {
      setError(e.message)
      setRefreshing(false)
    }
  }

  async function handleSave() {
    if (!name.trim()) { setError('Give the target a name.'); return }
    if (!cluster?.bootstrap_servers) { setError('Add at least one seed broker.'); setActiveTab('cluster'); return }
    const badScrapeTarget = (prometheus?.scrape_targets || []).find(t => !SCRAPE_TARGET.test(t))
    if (badScrapeTarget) {
      setError(`Scrape target "${badScrapeTarget}" must be host:port, not a URL. For Redpanda Cloud, paste the scrape config YAML instead.`)
      setActiveTab('prometheus')
      return
    }
    setSaving(true)
    setError(null)
    try {
      await onSave({
        name: name.trim(),
        zones: parseZones(zones),
        cluster,
        prometheus: hasScrapeConfig(prometheus) ? prometheus : null,
        // Where an imported target came from; refresh needs it.
        source: initial?.source ?? null,
      })
    } catch (e) {
      setError(e.message)
      setSaving(false)
    }
  }

  return (
    <div>
      <div className="form-row">
        <div className="form-group">
          <label className="form-label" htmlFor="target-name">Name</label>
          <input id="target-name" className="form-input" value={name} onChange={e => setName(e.target.value)}
            placeholder="e.g. byoc-us-east-1" autoFocus={!initial} />
          <span className="form-hint">Shown on every run, and used as the <code>omb_target</code> label in Grafana.</span>
        </div>
        <div className="form-group">
          <label className="form-label" htmlFor="target-zones">Zones <span style={{ fontWeight: 400, color: 'var(--color-text-muted)' }}>(optional)</span></label>
          <input id="target-zones" className="form-input" value={zones} onChange={e => setZones(e.target.value)}
            placeholder="us-east-1a, us-east-1b" />
          <span className="form-hint">Where the brokers run. For your reference only; nothing acts on it yet.</span>
        </div>
      </div>

      <div className="tabs">
        <button type="button" className={`tab${activeTab === 'cluster' ? ' active' : ''}`} onClick={() => setActiveTab('cluster')}>
          Cluster Connectivity
        </button>
        <button type="button" className={`tab${activeTab === 'prometheus' ? ' active' : ''}`} onClick={() => setActiveTab('prometheus')}>
          Prometheus
        </button>
      </div>

      {/* Both sections stay mounted so switching tabs keeps what was typed. */}
      <div style={{ display: activeTab === 'cluster' ? 'block' : 'none' }}>
        <ClusterSection initial={initial?.cluster} onChange={handleClusterChange} />
      </div>
      <div style={{ display: activeTab === 'prometheus' ? 'block' : 'none' }}>
        <PrometheusSection initial={initial?.prometheus} onChange={setPrometheus} />
      </div>

      {initial?.source && (
        <div className="text-muted text-small mt-16">
          Imported from the cluster manager (cluster {initial.source.cluster_name}).
          {onRefresh && ' Refresh fetches its seed brokers, scrape targets and zones again and saves them straight away; other changes in this form are discarded.'}
        </div>
      )}
      {refreshResult && <div className="mt-8"><RefreshResult result={refreshResult} /></div>}
      {error && <div className="alert alert-error mt-16">{error}</div>}
      {testResult && (
        <div className={`test-result ${testResult.success ? 'success' : 'error'} mt-16`} style={{ fontFamily: 'inherit' }}>
          {testResult.message}
        </div>
      )}

      <div className="flex gap-8 mt-20">
        <button type="button" className="btn btn-primary" onClick={handleSave} disabled={saving}>
          {saving ? <><span className="spinner" /> Saving…</> : 'Save'}
        </button>
        {onTest && (
          <button type="button" className="btn btn-secondary" onClick={handleTest} disabled={testing || saving}>
            {testing ? <><span className="spinner" /> Testing…</> : 'Test connection'}
          </button>
        )}
        {onRefresh && (
          <button type="button" className="btn btn-secondary" onClick={handleRefresh} disabled={refreshing || saving}>
            {refreshing ? <><span className="spinner" /> Refreshing…</> : 'Refresh from cluster manager'}
          </button>
        )}
        <button type="button" className="btn btn-secondary" onClick={onCancel} disabled={saving}>
          Cancel
        </button>
      </div>
    </div>
  )
}
