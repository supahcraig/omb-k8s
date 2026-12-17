import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

vi.mock('../../api.js', () => ({
  listTargets: vi.fn(),
  listRuns: vi.fn(),
  getRun: vi.fn(),
  createRun: vi.fn(),
  createSweep: vi.fn(),
  getSweepRuns: vi.fn(),
  listWorkerPools: vi.fn(),
  listDrivers: vi.fn(async () => []),
  listWorkloads: vi.fn(async () => []),
}))

import * as api from '../../api.js'
import { SettingsProvider } from '../../context/SettingsContext.jsx'
import { WorkerProvider } from '../../context/WorkerContext.jsx'
import { LAST_TARGET_KEY } from '../../lib/targetUtils.js'
import NewRunPage from '../NewRunPage.jsx'

const alpha = { id: 1, name: 'alpha', zones: [], cluster: { mode: 'self-hosted', bootstrap_servers: 'alpha-broker:9092' } }
const beta  = { id: 2, name: 'beta',  zones: [], cluster: { mode: 'self-hosted', bootstrap_servers: 'beta-broker:9092' } }

function renderPage(state) {
  return render(
    <MemoryRouter initialEntries={[{ pathname: '/runs/new', state }]}>
      <SettingsProvider>
        <WorkerProvider>
          <NewRunPage />
        </WorkerProvider>
      </SettingsProvider>
    </MemoryRouter>
  )
}

beforeEach(() => {
  localStorage.clear()
  vi.clearAllMocks()
  api.listRuns.mockResolvedValue([])
  api.listWorkerPools.mockResolvedValue([{ id: 'default', name: 'default', replicas: 2, status: 'ready' }])
  api.createRun.mockResolvedValue({ id: 42 })
})

const launchButton = () => screen.getByRole('button', { name: /launch run/i })
const picker = () => screen.getByLabelText(/^target/i)

describe('NewRunPage target picker', () => {
  it('asks for a target first when there are none', async () => {
    api.listTargets.mockResolvedValue([])
    renderPage()

    const link = await screen.findByRole('link', { name: /add a target/i })
    expect(link.getAttribute('href')).toBe('/targets')
    expect(launchButton().disabled).toBe(true)
  })

  it('defaults to the last target used', async () => {
    api.listTargets.mockResolvedValue([alpha, beta])
    localStorage.setItem(LAST_TARGET_KEY, '2')
    renderPage()

    await waitFor(() => expect(picker().value).toBe('2'))
  })

  it('starts on the original run\'s target when re-running it', async () => {
    api.listTargets.mockResolvedValue([alpha, beta])
    localStorage.setItem(LAST_TARGET_KEY, '2')
    renderPage({ driverContent: 'name: d\n', workloadContent: 'name: w\n', targetId: 1 })

    await waitFor(() => expect(picker().value).toBe('1'))
  })

  it('makes the user choose when there are several and none was used before', async () => {
    api.listTargets.mockResolvedValue([alpha, beta])
    renderPage()

    await waitFor(() => expect(picker().value).toBe(''))
    expect(launchButton().disabled).toBe(true)
  })

  it('launches against the selected target, with that target\'s brokers in the driver', async () => {
    api.listTargets.mockResolvedValue([alpha, beta])
    localStorage.setItem(LAST_TARGET_KEY, '2')
    renderPage()
    await waitFor(() => expect(picker().value).toBe('2'))

    fireEvent.change(picker(), { target: { value: '1' } })
    await waitFor(() => expect(launchButton().disabled).toBe(false))
    fireEvent.click(launchButton())

    await waitFor(() => expect(api.createRun).toHaveBeenCalledTimes(1))
    const body = api.createRun.mock.calls[0][0]
    expect(body.target_id).toBe(1)
    expect(body.driver_content).toContain('bootstrap.servers=alpha-broker:9092')
    expect(body.driver_content).not.toContain('beta-broker')
    expect(localStorage.getItem(LAST_TARGET_KEY)).toBe('1')
  })
})
