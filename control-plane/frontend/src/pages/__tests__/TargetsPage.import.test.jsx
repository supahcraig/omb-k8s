import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

vi.mock('../../api.js', () => ({
  listTargets: vi.fn(),
  createTarget: vi.fn(),
  updateTarget: vi.fn(),
  deleteTarget: vi.fn(),
  testTargetConnection: vi.fn(),
  testClusterConnection: vi.fn(),
  getScrapeHealth: vi.fn(),
  getSettings: vi.fn(),
  listImportableClusters: vi.fn(),
  getImportDraft: vi.fn(),
  refreshTarget: vi.fn(),
}))

import * as api from '../../api.js'
import { SettingsProvider } from '../../context/SettingsContext.jsx'
import TargetsPage from '../TargetsPage.jsx'

const SOURCE = { kind: 'cluster-manager', cluster_id: 'c1', cluster_name: 'perf-3az', refreshed_at: '2026-12-18T10:00:00' }

const byHand = {
  id: 1, name: 'by-hand', zones: [], source: null,
  cluster: { mode: 'self-hosted', bootstrap_servers: 'hand:9092', sasl_enabled: false, tls_enabled: false },
  prometheus: null,
}
const imported = {
  id: 2, name: 'perf-3az', zones: ['us-east-1a'], source: SOURCE,
  cluster: { mode: 'self-hosted', bootstrap_servers: '10.1.0.11:31092', sasl_enabled: false, tls_enabled: false },
  prometheus: { mode: 'self-hosted', scrape_targets: ['10.1.0.21:9644'], scrape_yaml: null },
}
const DRAFT = {
  name: 'perf-3az', zones: ['us-east-1a'],
  cluster: { mode: 'self-hosted', bootstrap_servers: '10.1.0.11:31092,10.1.0.12:31092', tls_enabled: false, sasl_enabled: false },
  prometheus: { mode: 'self-hosted', scrape_targets: ['10.1.0.21:9644', '10.1.0.22:9644'], scrape_yaml: null },
  source: SOURCE,
}

function renderPage() {
  return render(<MemoryRouter><SettingsProvider><TargetsPage /></SettingsProvider></MemoryRouter>)
}

async function openImport() {
  fireEvent.click(await screen.findByRole('button', { name: /import from cluster manager/i }))
}

beforeEach(() => {
  vi.clearAllMocks()
  api.listTargets.mockResolvedValue([byHand, imported])
  api.getScrapeHealth.mockResolvedValue({ available: true, targets: {} })
  api.getSettings.mockResolvedValue({ cluster_manager_address: 'http://10.3.0.9' })
  api.listImportableClusters.mockResolvedValue([
    { id: 'c1', name: 'perf-3az', state: 'running', running: true, zones: ['us-east-1a', 'us-east-1b', 'us-east-1c'], imported_as: null },
    { id: 'c2', name: 'idle', state: 'stopped', running: false, zones: [], imported_as: null },
    { id: 'c3', name: 'old', state: 'running', running: true, zones: ['us-east-1a'], imported_as: { id: 2, name: 'perf-3az' } },
  ])
  api.getImportDraft.mockResolvedValue(DRAFT)
})

describe('TargetsPage import from the cluster manager', () => {
  it('sends the user to Settings when no address is set', async () => {
    api.getSettings.mockResolvedValue({ cluster_manager_address: '' })
    renderPage()
    await openImport()

    const link = await screen.findByRole('link', { name: /settings/i })
    expect(link.getAttribute('href')).toBe('/settings')
    expect(screen.getByText(/cluster manager address/i)).toBeTruthy()
    expect(api.listImportableClusters).not.toHaveBeenCalled()
  })

  it('lists the clusters, with only running ones choosable', async () => {
    renderPage()
    await openImport()

    const running = (await screen.findByText('perf-3az', { selector: '[data-cluster-name]' })).closest('li')
    expect(within(running).getByRole('button', { name: /import/i }).disabled).toBe(false)
    const stopped = screen.getByText('idle', { selector: '[data-cluster-name]' }).closest('li')
    expect(within(stopped).getByRole('button', { name: /import/i }).disabled).toBe(true)
    expect(within(stopped).getByText(/stopped/)).toBeTruthy()
    const done = screen.getByText('old', { selector: '[data-cluster-name]' }).closest('li')
    expect(within(done).getByText(/imported as perf-3az/i)).toBeTruthy()
  })

  it('shows every zone of each cluster', async () => {
    renderPage()
    await openImport()

    const three = (await screen.findByText('perf-3az', { selector: '[data-cluster-name]' })).closest('li')
    expect(within(three).getByText(/us-east-1a, us-east-1b, us-east-1c/)).toBeTruthy()
    const one = screen.getByText('old', { selector: '[data-cluster-name]' }).closest('li')
    expect(within(one).getByText(/running · us-east-1a/)).toBeTruthy()
    const none = screen.getByText('idle', { selector: '[data-cluster-name]' }).closest('li')
    expect(within(none).getByText('stopped')).toBeTruthy()
  })

  it('shows why the clusters could not be listed', async () => {
    api.listImportableClusters.mockRejectedValue(new Error('The connection to http://10.3.0.9 was refused'))
    renderPage()
    await openImport()

    expect(await screen.findByText(/was refused/)).toBeTruthy()
  })

  it('opens the form filled from the draft, and saves only when asked, with its source', async () => {
    api.createTarget.mockResolvedValue({ ...imported, id: 3 })
    renderPage()
    await openImport()
    const running = (await screen.findByText('perf-3az', { selector: '[data-cluster-name]' })).closest('li')
    fireEvent.click(within(running).getByRole('button', { name: /import/i }))

    await waitFor(() => expect(screen.getByLabelText(/^name/i).value).toBe('perf-3az'))
    expect(api.getImportDraft).toHaveBeenCalledWith('c1')
    expect(screen.getByLabelText(/^zones/i).value).toBe('us-east-1a')
    expect(screen.getByText('10.1.0.12:31092')).toBeTruthy()
    expect(screen.getByLabelText(/scrape targets/i).value).toBe('10.1.0.21:9644,10.1.0.22:9644')
    expect(api.createTarget).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: /^save$/i }))

    await waitFor(() => expect(api.createTarget).toHaveBeenCalled())
    const body = api.createTarget.mock.calls[0][0]
    expect(body.source).toEqual(SOURCE)
    expect(body.cluster.bootstrap_servers).toBe('10.1.0.11:31092,10.1.0.12:31092')
    expect(body.cluster.tls_enabled).toBe(false)
    expect(body.cluster.sasl_enabled).toBe(false)
    expect(body.prometheus.scrape_targets).toEqual(['10.1.0.21:9644', '10.1.0.22:9644'])
  })

  it('fills the form again when a second cluster is chosen', async () => {
    api.getImportDraft
      .mockResolvedValueOnce(DRAFT)
      .mockResolvedValueOnce({ ...DRAFT, name: 'second', cluster: { ...DRAFT.cluster, bootstrap_servers: 'second:9092' } })
    renderPage()
    await openImport()
    const running = (await screen.findByText('perf-3az', { selector: '[data-cluster-name]' })).closest('li')
    fireEvent.click(within(running).getByRole('button', { name: /import/i }))
    await waitFor(() => expect(screen.getByLabelText(/^name/i).value).toBe('perf-3az'))

    await openImport()
    const again = (await screen.findByText('old', { selector: '[data-cluster-name]' })).closest('li')
    fireEvent.click(within(again).getByRole('button', { name: /import/i }))

    await waitFor(() => expect(screen.getByLabelText(/^name/i).value).toBe('second'))
    expect(screen.getByText('second:9092')).toBeTruthy()
  })
})

describe('TargetsPage refresh of imported targets', () => {
  it('shows where an imported target came from and when it was refreshed', async () => {
    renderPage()

    const row = (await screen.findByText('perf-3az', { selector: 'td > div:first-child' })).closest('tr')
    expect(within(row).getByText(/from the cluster manager/i)).toBeTruthy()
    expect(within(row).getByText(/refreshed/i)).toBeTruthy()
    const handRow = screen.getByText('by-hand').closest('tr')
    expect(within(handRow).queryByText(/from the cluster manager/i)).toBeNull()
    expect(within(handRow).queryByRole('button', { name: /refresh/i })).toBeNull()
  })

  it('refreshes a target from its row and shows what changed', async () => {
    api.refreshTarget.mockResolvedValue({
      refreshed: true, message: 'Refreshed from the cluster manager: 1 change(s).', notes: [],
      changes: [{ field: 'bootstrap_servers', before: '10.1.0.11:31092', after: '10.1.0.31:31092' }],
      target: { ...imported, cluster: { ...imported.cluster, bootstrap_servers: '10.1.0.31:31092' } },
    })
    renderPage()

    fireEvent.click(await screen.findByRole('button', { name: /refresh perf-3az/i }))

    await waitFor(() => expect(api.refreshTarget).toHaveBeenCalledWith(2))
    expect(await screen.findByText(/1 change/)).toBeTruthy()
    expect(screen.getByText(/10\.1\.0\.11:31092 → 10\.1\.0\.31:31092/)).toBeTruthy()
    expect(api.listTargets).toHaveBeenCalledTimes(2)
  })

  it('says why a refresh changed nothing', async () => {
    api.refreshTarget.mockResolvedValue({
      refreshed: false, message: 'Cluster "perf-3az" is not running (it is stopped). Nothing was changed.',
      changes: [], notes: [], target: imported,
    })
    renderPage()

    fireEvent.click(await screen.findByRole('button', { name: /refresh perf-3az/i }))

    expect(await screen.findByText(/is not running/)).toBeTruthy()
  })

  it('refreshes from the edit form and shows the new values there', async () => {
    api.refreshTarget.mockResolvedValue({
      refreshed: true, message: 'Refreshed from the cluster manager: 1 change(s).', notes: [],
      changes: [{ field: 'bootstrap_servers', before: '10.1.0.11:31092', after: '10.1.0.31:31092' }],
      target: { ...imported, cluster: { ...imported.cluster, bootstrap_servers: '10.1.0.31:31092' } },
    })
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: /edit perf-3az/i }))
    const form = screen.getByText(/edit perf-3az/i, { selector: 'h3' }).closest('.card')
    expect(within(form).getByText('10.1.0.11:31092')).toBeTruthy()

    fireEvent.click(within(form).getByRole('button', { name: /refresh from cluster manager/i }))

    expect(await within(form).findByText('10.1.0.31:31092')).toBeTruthy()
    expect(within(form).getByText(/1 change/)).toBeTruthy()
  })

  it('does not offer a form refresh for a target made by hand', async () => {
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: /edit by-hand/i }))

    expect(screen.queryByRole('button', { name: /refresh from cluster manager/i })).toBeNull()
  })

  it('keeps the source when an imported target is saved from the form', async () => {
    api.updateTarget.mockResolvedValue(imported)
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: /edit perf-3az/i }))

    fireEvent.click(screen.getByRole('button', { name: /^save$/i }))

    await waitFor(() => expect(api.updateTarget).toHaveBeenCalled())
    expect(api.updateTarget.mock.calls[0][1].source).toEqual(SOURCE)
  })
})
