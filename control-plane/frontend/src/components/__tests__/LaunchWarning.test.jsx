import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'

import LaunchWarning from '../LaunchWarning.jsx'

describe('LaunchWarning', () => {
  it('shows why the target was not refreshed at launch', () => {
    render(<LaunchWarning warning="Could not refresh target perf-3az from the cluster manager, so this run used its stored addresses." />)

    expect(screen.getByText(/used its stored addresses/)).toBeTruthy()
  })

  it('shows nothing for a run without a warning', () => {
    const { container } = render(<LaunchWarning warning={null} />)

    expect(container.textContent).toBe('')
  })
})
