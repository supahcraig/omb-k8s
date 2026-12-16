// Helpers for benchmark targets (the clusters a run can be pointed at).

export const LAST_TARGET_KEY = 'omb_last_target_id'

export function readLastTargetId() {
  try {
    const raw = localStorage.getItem(LAST_TARGET_KEY)
    const id = Number(raw)
    return raw !== null && Number.isInteger(id) ? id : null
  } catch { return null }
}

export function rememberTargetId(id) {
  try { localStorage.setItem(LAST_TARGET_KEY, String(id)) } catch {}
}

// Which target the New Run page starts on: the last one used if it still
// exists, else the only one. With several and no history the user must choose,
// so a run is never pointed at a cluster by accident.
export function pickDefaultTargetId(targets, rememberedId) {
  if (!targets?.length) return null
  if (targets.some(t => t.id === rememberedId)) return rememberedId
  return targets.length === 1 ? targets[0].id : null
}

export function parseZones(text) {
  return (text || '').split(/[\s,]+/).filter(Boolean)
}

export function formatZones(zones) {
  return zones?.length ? zones.join(', ') : '—'
}
