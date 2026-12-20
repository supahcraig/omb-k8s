import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

vi.mock('../../api.js', () => ({
  listTargets: vi.fn(),
  listRuns: vi.fn(),
  getRun: vi.fn(),
  createRun: vi.fn(),
  createSweep: vi.fn(),
  getSweepRuns: vi.fn(),
  listWorkerPools: vi.fn(),
  listPods: vi.fn(),
  listDrivers: vi.fn(async () => []),
  listWorkloads: vi.fn(async () => []),
}))

import * as api from '../../api.js'
import { SettingsProvider } from '../../context/SettingsContext.jsx'
import { WorkerProvider } from '../../context/WorkerContext.jsx'
import NewRunPage from '../NewRunPage.jsx'

const target = (zones) => ({ id: 1, name: 'perf', zones, cluster: { mode: 'self-hosted', bootstrap_servers: 'b:9092' } })
const POOL = { id: 'default', name: 'default', statefulset_name: 'omb-worker', replicas: 2, status: 'ready' }
const pods = (...zones) => ({ pods: zones.map((zone, i) => ({ name: `omb-worker-${i}`, zone })) })

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/runs/new']}>
      <SettingsProvider><WorkerProvider><NewRunPage /></WorkerProvider></SettingsProvider>
    </MemoryRouter>
  )
}

beforeEach(() => {
  localStorage.clear()
  vi.clearAllMocks()
  api.listRuns.mockResolvedValue([])
  api.listWorkerPools.mockResolvedValue([POOL])
})

const launchButton = () => screen.getByRole('button', { name: /launch run/i })

describe('NewRunPage zone note', () => {
  it('notes workers spread over several zones, without blocking the run', async () => {
    api.listTargets.mockResolvedValue([target(['us-east-1a', 'us-east-1b', 'us-east-1c'])])
    api.listPods.mockResolvedValue(pods('us-east-1a', 'us-east-1b'))
    renderPage()

    expect(await screen.findByText(/Workers are spread across 2 zones \(us-east-1a, us-east-1b\)/)).toBeTruthy()
    await waitFor(() => expect(launchButton().disabled).toBe(false))
  })

  it('notes workers in a zone the cluster is not in', async () => {
    api.listTargets.mockResolvedValue([target(['us-east-1a'])])
    api.listPods.mockResolvedValue(pods('us-east-1d', 'us-east-1d'))
    renderPage()

    expect(await screen.findByText(/Workers are in us-east-1d, a zone the cluster is not in \(us-east-1a\)/)).toBeTruthy()
  })

  it("says nothing when the workers are in one of the cluster's zones", async () => {
    api.listTargets.mockResolvedValue([target(['us-east-1a', 'us-east-1b', 'us-east-1c'])])
    api.listPods.mockResolvedValue(pods('us-east-1b', 'us-east-1b'))
    renderPage()

    await waitFor(() => expect(api.listPods).toHaveBeenCalled())
    await waitFor(() => expect(launchButton().disabled).toBe(false))
    expect(screen.queryByText(/cross-zone traffic/)).toBeNull()
  })

  it('says nothing when the target has no zones', async () => {
    api.listTargets.mockResolvedValue([target([])])
    api.listPods.mockResolvedValue(pods('us-east-1a', 'us-east-1b'))
    renderPage()

    await waitFor(() => expect(api.listPods).toHaveBeenCalled())
    expect(screen.queryByText(/cross-zone traffic/)).toBeNull()
  })

  it('says nothing when the pods cannot be read', async () => {
    api.listTargets.mockResolvedValue([target(['us-east-1a'])])
    api.listPods.mockRejectedValue(new Error('forbidden'))
    renderPage()

    await waitFor(() => expect(api.listPods).toHaveBeenCalled())
    await waitFor(() => expect(launchButton().disabled).toBe(false))
    expect(screen.queryByText(/cross-zone traffic/)).toBeNull()
  })
})
