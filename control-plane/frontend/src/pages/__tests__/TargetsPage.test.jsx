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
}))

import * as api from '../../api.js'
import { SettingsProvider } from '../../context/SettingsContext.jsx'
import TargetsPage from '../TargetsPage.jsx'

const alpha = {
  id: 1, name: 'alpha', zones: ['us-east-1a'],
  cluster: { mode: 'self-hosted', bootstrap_servers: 'alpha-broker:9092', sasl_enabled: false, tls_enabled: false },
  prometheus: { mode: 'self-hosted', scrape_targets: ['alpha-broker:9644'], scrape_yaml: null },
}

function renderPage() {
  return render(<MemoryRouter><SettingsProvider><TargetsPage /></SettingsProvider></MemoryRouter>)
}

beforeEach(() => {
  vi.clearAllMocks()
  api.listTargets.mockResolvedValue([alpha])
  api.getScrapeHealth.mockResolvedValue({ available: true, targets: {} })
})

describe('TargetsPage', () => {
  it('lists targets with their brokers and zones', async () => {
    renderPage()

    const row = (await screen.findByText('alpha')).closest('tr')
    expect(within(row).getByText('alpha-broker:9092')).toBeTruthy()
    expect(within(row).getByText('us-east-1a')).toBeTruthy()
  })

  it('says how to start when there are no targets', async () => {
    api.listTargets.mockResolvedValue([])
    renderPage()

    expect(await screen.findByText(/no targets yet/i)).toBeTruthy()
  })

  it('creates a target from the form', async () => {
    api.createTarget.mockResolvedValue({ ...alpha, id: 2, name: 'gamma' })
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: /add target/i }))

    fireEvent.change(screen.getByLabelText(/^name/i), { target: { value: 'gamma' } })
    fireEvent.change(screen.getByLabelText(/^zones/i), { target: { value: 'us-east-1b, us-east-1c' } })
    const brokers = screen.getByPlaceholderText(/hostname:9092/i)
    fireEvent.change(brokers, { target: { value: 'g1:9092,g2:9092' } })
    fireEvent.keyDown(brokers, { key: 'Enter' })
    fireEvent.click(screen.getByRole('button', { name: /^save/i }))

    await waitFor(() => expect(api.createTarget).toHaveBeenCalledTimes(1))
    const body = api.createTarget.mock.calls[0][0]
    expect(body.name).toBe('gamma')
    expect(body.zones).toEqual(['us-east-1b', 'us-east-1c'])
    expect(body.cluster.bootstrap_servers).toBe('g1:9092,g2:9092')
    expect(body.cluster.sasl_password).toBe(null)
    expect(body.prometheus).toBe(null)
  })

  it('edits a target without resending its saved password', async () => {
    const secured = { ...alpha, cluster: { ...alpha.cluster, sasl_enabled: true, sasl_mechanism: 'PLAIN', sasl_username: 'u', sasl_password: 's3cret' } }
    api.listTargets.mockResolvedValue([secured])
    api.updateTarget.mockResolvedValue(secured)
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: /edit alpha/i }))

    fireEvent.change(screen.getByLabelText(/^name/i), { target: { value: 'alpha-2' } })
    fireEvent.click(screen.getByRole('button', { name: /^save/i }))

    await waitFor(() => expect(api.updateTarget).toHaveBeenCalledTimes(1))
    const [id, body] = api.updateTarget.mock.calls[0]
    expect(id).toBe(1)
    expect(body.name).toBe('alpha-2')
    expect(body.cluster.sasl_password).toBe(null)
    expect(body.prometheus.scrape_targets).toEqual(['alpha-broker:9644'])
  })

  it('tests the connection of a saved target and shows the result', async () => {
    api.testTargetConnection.mockResolvedValue({ success: true, message: 'Successfully connected to broker at alpha-broker:9092.' })
    renderPage()

    fireEvent.click(await screen.findByRole('button', { name: /test alpha/i }))

    expect(await screen.findByText(/successfully connected/i)).toBeTruthy()
    expect(api.testTargetConnection).toHaveBeenCalledWith(1)
  })

  async function openNewTargetWithBroker() {
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: /add target/i }))
    fireEvent.change(screen.getByLabelText(/^name/i), { target: { value: 'gamma' } })
    const brokers = screen.getByPlaceholderText(/hostname:9092/i)
    fireEvent.change(brokers, { target: { value: 'g1:9092' } })
    fireEvent.keyDown(brokers, { key: 'Enter' })
    fireEvent.click(screen.getByRole('button', { name: /^prometheus/i }))
  }

  it('keeps pasted scrape YAML when the scrape targets field is also filled in', async () => {
    api.createTarget.mockResolvedValue({ ...alpha, id: 2, name: 'gamma' })
    await openNewTargetWithBroker()
    const yaml = 'job_name: cloud\nstatic_configs:\n  - targets: [c:443]'

    fireEvent.change(screen.getByLabelText(/scrape config yaml/i), { target: { value: yaml } })
    fireEvent.change(screen.getByLabelText(/scrape targets/i), { target: { value: 'https://c.example/public_metrics' } })
    fireEvent.click(screen.getByRole('button', { name: /^save/i }))

    await waitFor(() => expect(api.createTarget).toHaveBeenCalledTimes(1))
    const [body] = api.createTarget.mock.calls[0]
    expect(body.prometheus.mode).toBe('byoc')
    expect(body.prometheus.scrape_yaml).toBe(yaml)
  })

  it('says on save whether the target has broker metrics', async () => {
    api.createTarget.mockResolvedValue({ ...alpha, id: 2, name: 'gamma', prometheus: null })
    await openNewTargetWithBroker()

    fireEvent.click(screen.getByRole('button', { name: /^save/i }))

    expect(await screen.findByText(/"gamma" added without broker metrics/i)).toBeTruthy()
  })

  it('refuses a URL in scrape targets instead of saving something Prometheus cannot scrape', async () => {
    await openNewTargetWithBroker()

    fireEvent.change(screen.getByLabelText(/scrape targets/i), { target: { value: 'https://c.example/public_metrics' } })
    fireEvent.click(screen.getByRole('button', { name: /^save/i }))

    expect(await screen.findByText(/host:port/i, { selector: '.alert' })).toBeTruthy()
    expect(api.createTarget).not.toHaveBeenCalled()
  })

  function health(state, extra = {}) {
    api.getScrapeHealth.mockResolvedValue({ available: true, targets: { 1: { state, up: 0, down: 0, error: null, ...extra } } })
  }

  it('ticks a target whose metrics Prometheus is scraping', async () => {
    health('up', { up: 3 })
    renderPage()

    const row = (await screen.findByText('alpha')).closest('tr')
    expect(await within(row).findByText(/✓ Scraping/)).toBeTruthy()
  })

  it('shows why a target is not being scraped', async () => {
    health('down', { down: 1, error: 'server returned HTTP status 401 Unauthorized' })
    renderPage()

    const row = (await screen.findByText('alpha')).closest('tr')
    expect(await within(row).findByText(/✗ Not scraping/)).toBeTruthy()
    expect(within(row).getByText(/401 Unauthorized/)).toBeTruthy()
  })

  it('says a new or changed scrape config is waiting for Prometheus', async () => {
    health('pending')
    renderPage()

    const row = (await screen.findByText('alpha')).closest('tr')
    expect(await within(row).findByText(/waiting for prometheus to pick up the change/i)).toBeTruthy()
  })

  it('says plainly when a target has no broker metrics set up', async () => {
    api.listTargets.mockResolvedValue([{ ...alpha, prometheus: null }])
    health('none')
    renderPage()

    const row = (await screen.findByText('alpha')).closest('tr')
    expect(await within(row).findByText(/not set up/i)).toBeTruthy()
  })

  it('does not tick anything when Prometheus cannot be asked', async () => {
    api.getScrapeHealth.mockRejectedValue(new Error('boom'))
    renderPage()

    const row = (await screen.findByText('alpha')).closest('tr')
    expect(within(row).getByText(/1 scrape target/)).toBeTruthy()
    expect(within(row).queryByText(/✓/)).toBeNull()
  })

  it('shows the metrics endpoint result next to the broker result when testing a saved target', async () => {
    api.testTargetConnection.mockResolvedValue({
      success: true, message: 'Successfully connected to broker at alpha-broker:9092.',
      metrics: { success: false, message: 'https://c/metrics rejected the credentials (HTTP 401).' },
    })
    renderPage()

    fireEvent.click(await screen.findByRole('button', { name: /test alpha/i }))

    const row = (await screen.findByText(/successfully connected/i)).closest('tr')
    expect(within(row).getByText(/rejected the credentials \(HTTP 401\)/i)).toBeTruthy()
    expect(within(row).getByText('✗')).toBeTruthy()
  })

  it('says when a tested target has no broker metrics set up', async () => {
    api.testTargetConnection.mockResolvedValue({
      success: true, message: 'Successfully connected.',
      metrics: { success: null, message: 'Broker metrics are not set up for this target.' },
    })
    renderPage()

    fireEvent.click(await screen.findByRole('button', { name: /test alpha/i }))

    expect(await screen.findByText(/broker metrics are not set up/i)).toBeTruthy()
  })

  it('opens a target for editing when its row is clicked', async () => {
    renderPage()

    fireEvent.click(await screen.findByText('alpha-broker:9092'))

    expect(await screen.findByText('Edit alpha')).toBeTruthy()
    expect(screen.getByLabelText(/^name/i).value).toBe('alpha')
  })

  it('does not open the editor when a button in the row is clicked', async () => {
    api.testTargetConnection.mockResolvedValue({ success: true, message: 'Successfully connected.' })
    renderPage()

    fireEvent.click(await screen.findByRole('button', { name: /test alpha/i }))

    await screen.findByText(/successfully connected/i)
    expect(screen.queryByText('Edit alpha')).toBeNull()
  })

  it('tests a new target from the form before it is saved', async () => {
    api.testClusterConnection.mockResolvedValue({ success: true, message: 'Successfully connected to broker at g1:9092.' })
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: /add target/i }))
    const brokers = screen.getByPlaceholderText(/hostname:9092/i)
    fireEvent.change(brokers, { target: { value: 'g1:9092' } })
    fireEvent.keyDown(brokers, { key: 'Enter' })

    fireEvent.click(screen.getByRole('button', { name: /^test connection/i }))

    expect(await screen.findByText(/successfully connected to broker at g1:9092/i)).toBeTruthy()
    const [body] = api.testClusterConnection.mock.calls[0]
    expect(body.cluster.bootstrap_servers).toBe('g1:9092')
    expect(body.target_id).toBe(null)
    expect(api.createTarget).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: /^save/i })).toBeTruthy()
  })

  it('tests an edit with the form settings, naming the target for its saved password', async () => {
    api.testClusterConnection.mockResolvedValue({ success: false, message: 'Could not reach broker at alpha-broker:9092.' })
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: /edit alpha/i }))

    fireEvent.click(screen.getByRole('button', { name: /^test connection/i }))

    expect(await screen.findByText(/could not reach broker/i)).toBeTruthy()
    const [body] = api.testClusterConnection.mock.calls[0]
    expect(body.target_id).toBe(1)
    expect(body.cluster.bootstrap_servers).toBe('alpha-broker:9092')
    expect(api.updateTarget).not.toHaveBeenCalled()
  })

  it('drops the test result once the settings it was for are changed', async () => {
    api.testClusterConnection.mockResolvedValue({ success: true, message: 'Successfully connected to broker at alpha-broker:9092.' })
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: /edit alpha/i }))
    fireEvent.click(screen.getByRole('button', { name: /^test connection/i }))
    await screen.findByText(/successfully connected/i)

    // Remove the broker chip: the settings are no longer the ones that were tested.
    fireEvent.click(screen.getByRole('button', { name: '×' }))

    await waitFor(() => expect(screen.queryByText(/successfully connected/i)).toBeNull())
  })

  it('asks for a broker before testing', async () => {
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: /add target/i }))

    fireEvent.click(screen.getByRole('button', { name: /^test connection/i }))

    expect(await screen.findByText(/add at least one seed broker/i)).toBeTruthy()
    expect(api.testClusterConnection).not.toHaveBeenCalled()
  })

  it('deletes after confirmation and shows why when the server refuses', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    api.deleteTarget.mockRejectedValue(new Error('Target "alpha" is in use by run 7.'))
    renderPage()

    fireEvent.click(await screen.findByRole('button', { name: /delete alpha/i }))

    expect(await screen.findByText(/in use by run 7/i)).toBeTruthy()
    expect(api.deleteTarget).toHaveBeenCalledWith(1)
  })
})
