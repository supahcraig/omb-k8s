// The control plane's own build, for the foot of the nav (GET /api/meta, `build`).
// A release reads "v1.4.0 · 689fbf7". Any other version already carries its commit
// ("v1.4.0+689fbf7", "v1.4.0+689fbf7.local"), so it is shown as it is. "dev" reads
// "dev build". Returns null until there is an answer, so nothing is shown before it.
export function buildLabel(build) {
  if (!build || !build.version) return null
  const short = (build.commit || '').slice(0, 7)
  let label
  if (build.version === 'dev') label = 'dev build'
  else if (build.version.includes('+') || !short) label = `v${build.version}`
  else label = `v${build.version} · ${short}`
  const title = [
    `Control plane ${build.version}`,
    build.commit && `commit ${build.commit}`,
    build.built && `built ${build.built}`,
  ].filter(Boolean).join('\n')
  return { label, title }
}
