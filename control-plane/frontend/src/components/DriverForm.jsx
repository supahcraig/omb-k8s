import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  DRIVER_OPTIONS,
  KNOWN_PROP_OPTIONS,
  parseDriverYaml,
  buildDriverYaml,
  buildCommonConfigFromCluster,
  deriveProtocol,
} from '../lib/driverFormUtils.js'

export { buildDriverYaml }

const DEFAULTS = {
  driver: 'redpanda',
  replicationFactor: 3,
  reset: true,
}

let _nextId = 0
function makeRow(key = '', value = '') { return { _id: ++_nextId, key, value } }

const DEFAULT_TOPIC_CONFIG = [
  makeRow('retention.ms', '3600000'),
]

const DEFAULT_PRODUCER_CONFIG = [
  makeRow('acks',       'all'    ),
  makeRow('linger.ms',  '1'      ),
  makeRow('batch.size', '131072' ),
]

const DEFAULT_CONSUMER_CONFIG = [
  makeRow('auto.offset.reset',  'earliest'),
  makeRow('enable.auto.commit', 'false'   ),
]

const DRIVER_COLOR = '#818cf8'

function SectionDivider({ label }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 8, margin: '16px 0 8px' }}>
      <span style={{
        fontSize: 10, fontWeight: 700, textTransform: 'uppercase',
        letterSpacing: '0.1em', color: DRIVER_COLOR, whiteSpace: 'nowrap',
      }}>
        {label}
      </span>
      <div style={{ flex: 1, height: 1, background: DRIVER_COLOR, opacity: 0.35 }} />
    </div>
  )
}

function PropertySection({ title, rows, onChange }) {
  function addRow() {
    onChange([...rows, makeRow()])
  }
  function updateRow(i, field, val) {
    onChange(rows.map((r, idx) => idx === i ? { ...r, [field]: val } : r))
  }
  function removeRow(i) {
    onChange(rows.filter((_, idx) => idx !== i))
  }
  return (
    <div style={{ marginBottom: 16 }}>
      {title && <SectionDivider label={title} />}
      {rows.map((row, i) => {
        const def = KNOWN_PROP_OPTIONS[row.key]
        const knownProp = def && (row.value === '' || def.options.includes(row.value)) ? def : null
        return (
          <div key={row._id} style={{ display: 'grid', gridTemplateColumns: '1fr 1fr auto', gap: 8, marginBottom: 6 }}>
            <input
              className="form-input"
              placeholder="key"
              value={row.key}
              onChange={e => updateRow(i, 'key', e.target.value)}
            />
            {knownProp ? (
              <select
                className="form-select"
                value={row.value}
                onChange={e => updateRow(i, 'value', e.target.value)}
              >
                {knownProp.options.map(opt => (
                  <option key={opt} value={opt}>{opt}</option>
                ))}
              </select>
            ) : (
              <input
                className="form-input"
                placeholder="value"
                value={row.value}
                onChange={e => updateRow(i, 'value', e.target.value)}
              />
            )}
            <button type="button" className="btn btn-danger btn-sm" onClick={() => removeRow(i)}>×</button>
          </div>
        )
      })}
      <button type="button" className="btn btn-secondary btn-sm" onClick={addRow}>
        + Add property
      </button>
    </div>
  )
}

// `target` is the benchmark target selected on the New Run page (or null).
// Its cluster settings are the only source of the common config.
export default function DriverForm({ onChange, initialYaml, target }) {
  const cluster = target?.cluster
  const hasCluster = !!cluster?.bootstrap_servers

  const {
    values: parsedValues,
    topicConfig:    pt,
    producerConfig: pp,
    consumerConfig: pc,
    commonConfig:   pcc,
  } = parseDriverYaml(initialYaml)

  const hasInitialYaml = !!initialYaml
  const wrap = rows => rows.map(r => makeRow(r.key, r.value))

  const [values,         setValues]         = useState({ ...DEFAULTS, ...parsedValues })
  const [topicConfig,    setTopicConfig]    = useState(pt.length  > 0 ? wrap(pt)  : hasInitialYaml ? []   : DEFAULT_TOPIC_CONFIG)
  const [producerConfig, setProducerConfig] = useState(pp.length  > 0 ? wrap(pp)  : hasInitialYaml ? []   : DEFAULT_PRODUCER_CONFIG)
  const [consumerConfig, setConsumerConfig] = useState(pc.length  > 0 ? wrap(pc)  : hasInitialYaml ? []   : DEFAULT_CONSUMER_CONFIG)
  // Always start empty and let the effect below populate from the selected target.
  // Do NOT initialize from buildCommonConfigFromCluster(cluster) here — that produces rows
  // without _id fields (duplicate React keys), which causes reconciliation crashes when the
  // targets API response arrives before this component's first render.
  const [commonConfig,   setCommonConfig]   = useState([])
  const [showCommon,     setShowCommon]     = useState(false)

  useEffect(() => {
    onChange?.(buildDriverYaml(values, { topicConfig, producerConfig, consumerConfig, commonConfig }))
  }, [values, topicConfig, producerConfig, consumerConfig, commonConfig])

  // Rebuild the common config whenever the selected target, or its saved
  // connection settings, change. It is never taken from stored YAML, so a run
  // cannot carry one cluster's brokers while being recorded against another.
  const clusterKey = JSON.stringify(cluster ?? null)
  useEffect(() => {
    setCommonConfig(buildCommonConfigFromCluster(cluster).map(r => makeRow(r.key, r.value)))
  }, [clusterKey])

  function setField(key, val) {
    setValues(prev => ({ ...prev, [key]: val }))
  }

  return (
    <div>
      {/* Connection info — read-only, from the selected target */}
      <div className="connection-box">
        <div className="section-label">Connection — from target{target?.name ? ` ${target.name}` : ''}</div>
        {hasCluster ? (
          <div className="connection-grid">
            <span style={{ color: 'var(--color-text-muted)' }}>Brokers</span>
            <span>{cluster.bootstrap_servers}</span>
            <span style={{ color: 'var(--color-text-muted)' }}>Protocol</span>
            <span>{deriveProtocol(cluster)}</span>
            {cluster.sasl_enabled && <>
              <span style={{ color: 'var(--color-text-muted)' }}>Mechanism</span>
              <span>{cluster.sasl_mechanism}</span>
              <span style={{ color: 'var(--color-text-muted)' }}>Username</span>
              <span>{cluster.sasl_username || '—'}</span>
            </>}
          </div>
        ) : (
          <div style={{ fontSize: 13, color: 'var(--color-warning)' }}>
            No target selected — choose one above, or add one on the{' '}
            <Link to="/targets" style={{ color: 'var(--color-primary)' }}>Targets</Link>
            {' '}page.
          </div>
        )}
      </div>

      {/* Scalar fields */}
      <SectionDivider label="Per-Run Settings" />

      <div className="form-row">
        <div className="form-group">
          <label className="form-label">Driver</label>
          <select
            className="form-select"
            value={values.driver}
            onChange={e => setField('driver', e.target.value)}
          >
            {DRIVER_OPTIONS.map(o => (
              <option key={o.value} value={o.value}>{o.label}</option>
            ))}
          </select>
        </div>
        <div className="form-group">
          <label className="form-label">Replication Factor</label>
          <input
            type="number"
            className="form-input"
            value={values.replicationFactor}
            onChange={e => setField('replicationFactor', Number(e.target.value))}
          />
        </div>
      </div>

      <div className="form-group">
        <div className="toggle-row">
          <label className="toggle">
            <input
              type="checkbox"
              checked={values.reset}
              onChange={e => setField('reset', e.target.checked)}
            />
            <span className="toggle-slider" />
          </label>
          <span className="toggle-label">Reset Topic on Startup</span>
          <span
            className="chart-info-icon"
            title="When enabled, OMB deletes and recreates the benchmark topic before each run. This ensures a clean slate with no residual messages or offsets. Disable to reuse an existing topic — useful for consumer backlog tests or when you want to avoid topic recreation overhead between sweep runs."
          >i</span>
        </div>
      </div>

      {/* Sectioned config */}
      <PropertySection title="Topic Config"    rows={topicConfig}    onChange={setTopicConfig} />
      <PropertySection title="Producer Config" rows={producerConfig} onChange={setProducerConfig} />
      <PropertySection title="Consumer Config" rows={consumerConfig} onChange={setConsumerConfig} />

      <div
        onClick={() => setShowCommon(v => !v)}
        style={{ display: 'flex', alignItems: 'center', gap: 8, margin: '16px 0 8px', cursor: 'pointer', userSelect: 'none' }}
      >
        <span style={{ fontSize: 10, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.1em', color: DRIVER_COLOR, whiteSpace: 'nowrap' }}>
          {showCommon ? '▼' : '▶'} Common Config
        </span>
        <div style={{ flex: 1, height: 1, background: DRIVER_COLOR, opacity: 0.35 }} />
      </div>
      {showCommon && <PropertySection title="" rows={commonConfig} onChange={setCommonConfig} />}
    </div>
  )
}
