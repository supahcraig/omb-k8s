import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'

vi.mock('../../api.js', () => ({ getMeta: vi.fn() }))

import * as api from '../../api.js'
import VersionLabel from '../VersionLabel.jsx'

const SHA = '689fbf7d1c2e3f4a5b6c7d8e9f0a1b2c3d4e5f60'

beforeEach(() => vi.clearAllMocks())

describe('VersionLabel', () => {
  it('shows nothing until the API has answered', () => {
    api.getMeta.mockReturnValue(new Promise(() => {}))
    const { container } = render(<VersionLabel />)

    expect(container.textContent).toBe('')
  })

  it('shows the version once the API answers, with the details on hover', async () => {
    api.getMeta.mockResolvedValue({ build: { version: '1.4.0', commit: SHA, built: '2026-12-18T23:59:14Z' } })
    render(<VersionLabel />)

    const label = await screen.findByText('v1.4.0 · 689fbf7')
    expect(label.getAttribute('title')).toContain(SHA)
    expect(label.getAttribute('title')).toContain('2026-12-18T23:59:14Z')
  })

  it('shows nothing when the API fails', async () => {
    api.getMeta.mockRejectedValue(new Error('down'))
    const { container } = render(<VersionLabel />)
    await new Promise(r => setTimeout(r, 0))

    expect(container.textContent).toBe('')
  })
})
