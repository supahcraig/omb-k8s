import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { getSettings, updateSettings, getNetwork, testClusterManager } from '../api.js'
import { copyText } from '../lib/copyText.js'

// The cluster manager's screen and README send the user here by these names,
// and send them back to "Settings, API callers". Do not reword them.
const NETWORK_TITLE = "This install's network"
const ADDRESS_LABEL = 'Cluster manager address'
const ADDRESS_HINT = 'Shown in the cluster manager, Settings, API callers, a minute or two after the first caller is added'
const RANGES_TEXT = 'Enter these ranges in the cluster manager, Settings, API callers'

const UNKNOWN_NETWORK = { cloud: '', region: '', vpc_id: '', caller_cidrs: [] }

const mono = { fontFamily: 'var(--font-mono, monospace)', wordBreak: 'break-all' }
const labelCell = { textAlign: 'left', fontWeight: 500, padding: '2px 16px 2px 0', verticalAlign: 'top' }

// One value with its own copy button. An empty value is shown as "unknown".
function CopyRow({ value }) {
  const [state, setState] = useState('idle')
  if (!value) return <span className="text-muted">unknown</span>

  async function handleCopy() {
    setState((await copyText(value)) ? 'copied' : 'failed')
    setTimeout(() => setState('idle'), 2000)
  }

  return (
    <div data-copy-row style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 4 }}>
      <code style={mono}>{value}</code>
      <button type="button" className="btn btn-sm btn-secondary" aria-label={`Copy ${value}`} onClick={handleCopy}>
        {state === 'copied' ? 'Copied' : state === 'failed' ? 'Copy failed' : 'Copy'}
      </button>
    </div>
  )
}

function NetworkSection({ network }) {
  const ranges = network.caller_cidrs || []
  return (
    <div className="card" style={{ maxWidth: 760, marginBottom: 16 }}>
      <div className="card-body">
        <h3 style={{ marginTop: 0 }}>{NETWORK_TITLE}</h3>
        <p className="text-muted" style={{ marginBottom: 12 }}>
          Where this OMB install runs. The cluster manager needs the ranges below before it will answer this install.
        </p>

        <table style={{ borderCollapse: 'collapse' }}>
          <tbody>
            {[['Cloud', network.cloud], ['Region', network.region], ['VPC ID', network.vpc_id]].map(([label, value]) => (
              <tr key={label}>
                <th scope="row" style={labelCell}>{label}</th>
                <td style={{ padding: '2px 0' }}><CopyRow value={value} /></td>
              </tr>
            ))}
            <tr>
              <th scope="row" style={labelCell}>Ranges</th>
              <td style={{ padding: '2px 0' }}>
                {ranges.length ? ranges.map(range => <CopyRow key={range} value={range} />) : <CopyRow value="" />}
              </td>
            </tr>
          </tbody>
        </table>

        {ranges.length > 0 ? (
          <>
            <p style={{ marginTop: 12, marginBottom: 4 }}><strong>{RANGES_TEXT}</strong>, one caller per range.</p>
            <p className="text-muted text-small" style={{ marginTop: 0 }}>
              A caller added there gets the cluster manager's whole API, which has no login and can bring
              clusters up and down. Add only these ranges, not a wider one.
            </p>
            {network.cloud === 'azure' && (
              <p className="text-muted text-small">
                The cluster manager does not run on Azure, so on this install these values are for information only.
              </p>
            )}
          </>
        ) : (
          <p className="text-muted text-small">
            The ranges are not known to this install. Run <code>terraform apply</code> and
            then <code>make deploy</code> to fill them in.
          </p>
        )}
      </div>
    </div>
  )
}

// The cluster manager's network beside ours, after a successful test.
function NetworkComparison({ theirs, ours }) {
  const rows = [['Cloud', 'cloud'], ['Region', 'region'], ['VPC ID', 'vpc_id']]
  const cell = { padding: '2px 16px 2px 0', textAlign: 'left', verticalAlign: 'top' }
  return (
    <table style={{ borderCollapse: 'collapse', marginTop: 8 }}>
      <thead>
        <tr>
          <th style={cell}></th>
          <th style={cell}>Cluster manager</th>
          <th style={cell}>This install</th>
        </tr>
      </thead>
      <tbody>
        {rows.map(([label, key]) => (
          <tr key={key}>
            <th scope="row" style={{ ...cell, fontWeight: 500 }}>{label}</th>
            <td style={{ ...cell, ...mono }}>{theirs[key] || 'unknown'}</td>
            <td style={{ ...cell, ...mono }}>{ours[key] || 'unknown'}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function TestResult({ result }) {
  // Reaching it on a different network is legitimate (peering), so it is not styled as an error.
  const kind = !result.success ? 'alert-error' : result.same_network === true ? 'alert-success' : 'alert-info'
  return (
    // .alert is a flex row; display: block stacks the message, the comparison and the steps.
    <div className={`alert ${kind}`} data-testid="cluster-manager-test-result" style={{ marginTop: 12, display: 'block' }}>
      <div>{result.success ? '✓ ' : '✗ '}{result.message}</div>
      {result.success && result.theirs && <NetworkComparison theirs={result.theirs} ours={result.ours || UNKNOWN_NETWORK} />}
      {result.steps?.length > 0 && (
        <>
          <div style={{ marginTop: 8 }}>What to do, in order:</div>
          <ol style={{ margin: '4px 0 0', paddingLeft: 20 }}>
            {result.steps.map(step => <li key={step}>{step}</li>)}
          </ol>
        </>
      )}
    </div>
  )
}

function ClusterManagerSection() {
  const [address, setAddress] = useState('')
  const [saving, setSaving] = useState(false)
  const [testing, setTesting] = useState(false)
  const [notice, setNotice] = useState(null)   // { kind: 'success' | 'error', text }
  const [result, setResult] = useState(null)

  useEffect(() => {
    getSettings()
      .then(s => setAddress(s?.cluster_manager_address || ''))
      .catch(() => { /* the field just starts empty */ })
  }, [])

  function handleChange(e) {
    setAddress(e.target.value)
    setResult(null)
    setNotice(null)
  }

  async function handleSave() {
    setSaving(true)
    setNotice(null)
    try {
      const saved = await updateSettings({ cluster_manager_address: address })
      setAddress(saved?.cluster_manager_address || '')
      setNotice({ kind: 'success', text: saved?.cluster_manager_address ? 'Saved.' : 'Saved. No cluster manager is set.' })
    } catch (err) {
      setNotice({ kind: 'error', text: err.message })
    } finally {
      setSaving(false)
    }
  }

  async function handleTest() {
    setTesting(true)
    setNotice(null)
    setResult(null)
    try {
      setResult(await testClusterManager(address))
    } catch (err) {
      setNotice({ kind: 'error', text: `The test could not be run: ${err.message}` })
    } finally {
      setTesting(false)
    }
  }

  return (
    <div className="card" style={{ maxWidth: 760, marginBottom: 16 }}>
      <div className="card-body">
        <h3 style={{ marginTop: 0 }}>Cluster manager</h3>
        <div className="form-group">
          <label className="form-label" htmlFor="cluster-manager-address">{ADDRESS_LABEL}</label>
          <input
            id="cluster-manager-address"
            className="form-input"
            value={address}
            onChange={handleChange}
            placeholder="http://10.3.0.9"
            spellCheck={false}
            autoComplete="off"
          />
          <span className="form-hint">{ADDRESS_HINT}</span>
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          <button type="button" className="btn btn-primary" onClick={handleSave} disabled={saving}>
            {saving ? 'Saving…' : 'Save'}
          </button>
          <button type="button" className="btn btn-secondary" onClick={handleTest} disabled={testing}>
            {testing ? 'Testing…' : 'Test'}
          </button>
        </div>
        {notice && (
          <div className={`alert alert-${notice.kind}`} style={{ marginTop: 12 }}>{notice.text}</div>
        )}
        {result && <TestResult result={result} />}
      </div>
    </div>
  )
}

// Install-wide settings. Cluster connectivity and Prometheus scrape config
// belong to each benchmark target, not here.
export default function SettingsPage() {
  const [network, setNetwork] = useState(UNKNOWN_NETWORK)

  useEffect(() => {
    getNetwork()
      .then(n => setNetwork({ ...UNKNOWN_NETWORK, ...n }))
      .catch(() => setNetwork(UNKNOWN_NETWORK))
  }, [])

  return (
    <div>
      <div className="page-header">
        <h1 className="page-title">Settings</h1>
      </div>

      <NetworkSection network={network} />
      <ClusterManagerSection />

      <div className="card" style={{ maxWidth: 760 }}>
        <div className="card-body">
          <h3 style={{ marginTop: 0 }}>Benchmark behaviour</h3>
          <p className="text-muted" style={{ marginBottom: 0 }}>
            There is nothing to configure here yet. Cluster connectivity and Prometheus scrape
            settings are set per cluster on the{' '}
            <Link to="/targets" style={{ color: 'var(--color-primary)' }}>Targets</Link> page.
          </p>
        </div>
      </div>
    </div>
  )
}
