import { useEffect, useState } from 'react'
import { getMeta } from '../api.js'
import { buildLabel } from '../lib/buildLabel.js'

// Which version of the control plane is running, quietly, at the foot of the nav.
// Nothing is shown until the API has answered (or if it does not).
export default function VersionLabel() {
  const [build, setBuild] = useState(null)

  useEffect(() => {
    let live = true
    getMeta().then(meta => { if (live) setBuild(buildLabel(meta?.build)) }).catch(() => {})
    return () => { live = false }
  }, [])

  if (!build) return null
  return <div className="nav-version" title={build.title}>{build.label}</div>
}
