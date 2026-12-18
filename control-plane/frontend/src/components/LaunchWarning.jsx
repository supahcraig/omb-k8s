// Shown on a run whose imported target could not be refreshed from the
// cluster manager when it started. The run used the target's stored addresses.
export default function LaunchWarning({ warning }) {
  if (!warning) return null
  return (
    <div className="alert alert-warning" style={{ marginBottom: 16 }}>
      <strong>Target not refreshed at launch.</strong> {warning}
    </div>
  )
}
