// The benchmark target a run or sweep was pointed at. `name` is the snapshot
// stored on the run, so it still reads correctly after the target is renamed
// or deleted. Runs from before targets existed have none and show a dash.
export default function TargetBadge({ name }) {
  return (
    <span
      className="badge"
      title={name ? 'The cluster this benchmark ran against' : 'This run predates targets'}
      style={{ background: 'rgba(96,165,250,0.12)', color: '#93c5fd', border: '1px solid rgba(96,165,250,0.3)' }}
    >
      Target: {name || '—'}
    </span>
  )
}
