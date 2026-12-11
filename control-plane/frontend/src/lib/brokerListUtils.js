// Adds the broker addresses in `raw` to `existing`. `raw` may hold one address
// or a pasted list separated by commas, spaces or newlines. Addresses already
// present are skipped.
export function addBrokers(existing, raw) {
  const out = [...existing]
  for (const addr of raw.split(/[\s,]+/)) {
    if (addr && !out.includes(addr)) out.push(addr)
  }
  return out
}
