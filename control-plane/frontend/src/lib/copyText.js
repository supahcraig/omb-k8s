// Copy text to the clipboard. Returns true if it worked.
//
// navigator.clipboard only exists on HTTPS and localhost, and the OMB UI is
// normally served over plain HTTP from a load balancer, so there is a fallback
// through a hidden textarea.
export async function copyText(text) {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text)
      return true
    }
  } catch { /* fall through to the textarea */ }

  const area = document.createElement('textarea')
  area.value = text
  area.setAttribute('readonly', '')
  area.style.position = 'fixed'
  area.style.opacity = '0'
  document.body.appendChild(area)
  area.select()
  try {
    return document.execCommand('copy')
  } catch {
    return false
  } finally {
    document.body.removeChild(area)
  }
}
