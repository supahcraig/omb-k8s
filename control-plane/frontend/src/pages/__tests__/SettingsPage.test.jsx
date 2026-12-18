import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

vi.mock('../../api.js', () => ({
  getSettings: vi.fn(),
  updateSettings: vi.fn(),
  getNetwork: vi.fn(),
  testClusterManager: vi.fn(),
}))

import * as api from '../../api.js'
import SettingsPage from '../SettingsPage.jsx'

const network = {
  cloud: 'aws', region: 'us-east-1', vpc_id: 'vpc-0aaa',
  caller_cidrs: ['10.0.2.0/24', '10.0.3.0/24'],
}

const failed = {
  success: false, address: 'http://10.3.0.9', failure: 'timeout',
  message: 'http://10.3.0.9 timed out after 5 seconds.',
  theirs: null, ours: network, same_network: null,
  steps: [
    'Check the address is the private one shown in the cluster manager, Settings, API callers.',
    'Add these ranges as callers in the cluster manager, Settings, API callers: 10.0.2.0/24, 10.0.3.0/24.',
    'If a caller was just added, wait a minute or two and test again.',
  ],
}

function renderPage() {
  return render(<MemoryRouter><SettingsPage /></MemoryRouter>)
}

function section(title) {
  return screen.getByRole('heading', { name: title }).closest('.card')
}

let copied

beforeEach(() => {
  vi.clearAllMocks()
  copied = []
  Object.defineProperty(navigator, 'clipboard', {
    configurable: true,
    value: { writeText: vi.fn(async (text) => { copied.push(text) }) },
  })
  api.getNetwork.mockResolvedValue(network)
  api.getSettings.mockResolvedValue({ benchmark_behavior: {}, cluster_manager_address: '' })
})

describe("SettingsPage: This install's network", () => {
  it('shows every value and each range on its own line, each with a copy button', async () => {
    renderPage()
    await screen.findByText('10.0.2.0/24')
    const card = section("This install's network")

    for (const value of ['aws', 'us-east-1', 'vpc-0aaa', '10.0.2.0/24', '10.0.3.0/24']) {
      const row = within(card).getByText(value).closest('[data-copy-row]')
      expect(within(row).getByRole('button', { name: `Copy ${value}` })).toBeTruthy()
    }
    const first = within(card).getByText('10.0.2.0/24').closest('[data-copy-row]')
    expect(within(first).queryByText('10.0.3.0/24')).toBeNull()
  })

  it('says where the ranges go and what a caller there can do', async () => {
    renderPage()
    await screen.findByText('10.0.2.0/24')
    const card = section("This install's network")

    expect(within(card).getByText(/Enter these ranges in the cluster manager, Settings, API callers/)).toBeTruthy()
    expect(within(card).getByText(/whole API/)).toBeTruthy()
  })

  it('copies a value when its button is clicked', async () => {
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Copy 10.0.3.0/24' }))

    await waitFor(() => expect(copied).toEqual(['10.0.3.0/24']))
    expect(await screen.findByRole('button', { name: 'Copy 10.0.3.0/24' })).toHaveProperty('textContent', 'Copied')
  })

  it('shows unknown for values that were not passed in, with no copy button', async () => {
    api.getNetwork.mockResolvedValue({ cloud: '', region: '', vpc_id: '', caller_cidrs: [] })
    renderPage()
    const card = await waitFor(() => section("This install's network"))

    await waitFor(() => expect(within(card).getAllByText('unknown')).toHaveLength(4))
    expect(within(card).queryByRole('button', { name: /^Copy/ })).toBeNull()
    expect(within(card).getByText(/terraform apply/)).toBeTruthy()
  })

  it('still shows the page when the network cannot be read', async () => {
    api.getNetwork.mockRejectedValue(new Error('boom'))
    renderPage()
    const card = await waitFor(() => section("This install's network"))

    await waitFor(() => expect(within(card).getAllByText('unknown')).toHaveLength(4))
    expect(screen.getByLabelText('Cluster manager address')).toBeTruthy()
  })

  it('says the ranges are for information on Azure', async () => {
    api.getNetwork.mockResolvedValue({ ...network, cloud: 'azure', caller_cidrs: ['10.2.0.0/22'] })
    renderPage()

    expect(await screen.findByText(/does not run on Azure/)).toBeTruthy()
  })
})

describe('SettingsPage: Cluster manager address', () => {
  it('shows the saved address and where to find it', async () => {
    api.getSettings.mockResolvedValue({ cluster_manager_address: 'http://10.3.0.9' })
    renderPage()

    await waitFor(() => expect(screen.getByLabelText('Cluster manager address').value).toBe('http://10.3.0.9'))
    expect(screen.getByText(
      'Shown in the cluster manager, Settings, API callers, a minute or two after the first caller is added',
    )).toBeTruthy()
  })

  it('saves what is typed and shows the address as the server tidied it', async () => {
    api.updateSettings.mockResolvedValue({ cluster_manager_address: 'http://10.3.0.9' })
    renderPage()
    const input = await screen.findByLabelText('Cluster manager address')

    fireEvent.change(input, { target: { value: '10.3.0.9/' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(api.updateSettings).toHaveBeenCalledWith({ cluster_manager_address: '10.3.0.9/' }))
    await waitFor(() => expect(input.value).toBe('http://10.3.0.9'))
    expect(await screen.findByText(/Saved/)).toBeTruthy()
  })

  it('shows why a save was refused', async () => {
    api.updateSettings.mockRejectedValue(new Error('Cluster manager address: The address must start with http:// or https://.'))
    renderPage()

    fireEvent.change(await screen.findByLabelText('Cluster manager address'), { target: { value: 'ftp://x' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    expect(await screen.findByText(/must start with http/)).toBeTruthy()
  })

  it('tests the address as typed, before it is saved', async () => {
    api.testClusterManager.mockResolvedValue({
      success: true, address: 'http://10.3.0.9', failure: null,
      message: 'The cluster manager answered, and it is on the same network as this install.',
      theirs: { cloud: 'aws', region: 'us-east-1', vpc_id: 'vpc-0aaa' }, ours: network,
      same_network: true, steps: [],
    })
    renderPage()

    fireEvent.change(await screen.findByLabelText('Cluster manager address'), { target: { value: '10.3.0.9' } })
    fireEvent.click(screen.getByRole('button', { name: 'Test' }))

    await waitFor(() => expect(api.testClusterManager).toHaveBeenCalledWith('10.3.0.9'))
    expect(await screen.findByText(/on the same network as this install/)).toBeTruthy()
    expect(api.updateSettings).not.toHaveBeenCalled()
  })

  it('shows the cluster manager network beside ours on success', async () => {
    api.testClusterManager.mockResolvedValue({
      success: true, address: 'http://10.3.0.9', failure: null,
      message: 'The cluster manager answered. Its cloud or VPC ID differs from this install\'s. That is expected if the two networks are peered.',
      theirs: { cloud: 'aws', region: 'us-east-1', vpc_id: 'vpc-0bbb' }, ours: network,
      same_network: false, steps: [],
    })
    renderPage()
    fireEvent.change(await screen.findByLabelText('Cluster manager address'), { target: { value: '10.3.0.9' } })
    fireEvent.click(screen.getByRole('button', { name: 'Test' }))

    const result = await screen.findByTestId('cluster-manager-test-result')
    const vpcRow = within(result).getByText('VPC ID').closest('tr')
    expect(within(vpcRow).getByText('vpc-0bbb')).toBeTruthy()
    expect(within(vpcRow).getByText('vpc-0aaa')).toBeTruthy()
    expect(within(result).getByText(/peered/)).toBeTruthy()
    // A different network is not an error.
    expect(result.className).not.toMatch(/alert-error/)
  })

  it('shows what failed and the steps in order', async () => {
    api.testClusterManager.mockResolvedValue(failed)
    renderPage()
    fireEvent.change(await screen.findByLabelText('Cluster manager address'), { target: { value: '10.3.0.9' } })
    fireEvent.click(screen.getByRole('button', { name: 'Test' }))

    const result = await screen.findByTestId('cluster-manager-test-result')
    expect(result.className).toMatch(/alert-error/)
    expect(within(result).getByText(/timed out after 5 seconds/)).toBeTruthy()
    const steps = within(result).getAllByRole('listitem').map(li => li.textContent)
    expect(steps).toEqual(failed.steps)
    expect(within(result).getByRole('list').tagName).toBe('OL')
  })

  it('clears an old test result when the address is edited', async () => {
    api.testClusterManager.mockResolvedValue(failed)
    renderPage()
    const input = await screen.findByLabelText('Cluster manager address')
    fireEvent.change(input, { target: { value: '10.3.0.9' } })
    fireEvent.click(screen.getByRole('button', { name: 'Test' }))
    await screen.findByTestId('cluster-manager-test-result')

    fireEvent.change(input, { target: { value: '10.3.0.10' } })

    expect(screen.queryByTestId('cluster-manager-test-result')).toBeNull()
  })

  it('reports a test that could not be run at all', async () => {
    api.testClusterManager.mockRejectedValue(new Error('Failed to fetch'))
    renderPage()
    fireEvent.change(await screen.findByLabelText('Cluster manager address'), { target: { value: '10.3.0.9' } })
    fireEvent.click(screen.getByRole('button', { name: 'Test' }))

    expect(await screen.findByText(/Failed to fetch/)).toBeTruthy()
  })
})
