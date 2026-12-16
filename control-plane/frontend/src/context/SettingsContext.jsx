import { createContext, useContext, useEffect, useState } from 'react'
import { listTargets } from '../api.js'

// App-wide configuration the pages gate on. Today that is the list of
// benchmark targets: a run cannot start until at least one exists.
const SettingsContext = createContext(null)

export function SettingsProvider({ children }) {
  const [targets, setTargets] = useState(undefined)  // undefined = loading
  const [loadError, setLoadError] = useState(null)

  async function reload() {
    try {
      const data = await listTargets()
      setTargets(data)
      setLoadError(null)
    } catch (e) {
      setLoadError(e.message)
      setTargets([])
    }
  }

  useEffect(() => { reload() }, [])

  const hasTargets = !!targets?.length

  return (
    <SettingsContext.Provider value={{ targets, hasTargets, loadError, reload }}>
      {children}
    </SettingsContext.Provider>
  )
}

export function useSettings() {
  const ctx = useContext(SettingsContext)
  if (!ctx) throw new Error('useSettings must be used within SettingsProvider')
  return ctx
}
