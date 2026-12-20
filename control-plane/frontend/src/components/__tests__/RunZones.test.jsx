import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import RunZones, { ZoneTag } from '../RunZones.jsx'

const THREE = ['us-east-1a', 'us-east-1b', 'us-east-1c']

describe('RunZones (run detail)', () => {
  it('shows the worker zones, the target zones and one summary line', () => {
    render(<RunZones run={{ target_zones: THREE, worker_zones: ['us-east-1b'] }} />)

    expect(screen.getByText("Workers in one of the cluster's 3 zones (us-east-1b)")).toBeTruthy()
    expect(screen.getByText('us-east-1a, us-east-1b, us-east-1c')).toBeTruthy()
    expect(screen.getByText('Workers').nextSibling.textContent).toBe('us-east-1b')
  })

  it('shows unknown for a run from before zones were recorded', () => {
    render(<RunZones run={{ id: 3 }} />)

    expect(screen.getByText('Zones unknown')).toBeTruthy()
    expect(screen.getAllByText('unknown')).toHaveLength(2)
  })

  it('shows the side that is known when the other is not', () => {
    render(<RunZones run={{ target_zones: ['us-east-1a'], worker_zones: null }} />)

    expect(screen.getByText('Zones unknown')).toBeTruthy()
    expect(screen.getByText('us-east-1a')).toBeTruthy()
  })
})

describe('ZoneTag (lists and timeline)', () => {
  it('shows the short form with the full summary on hover', () => {
    render(<ZoneTag run={{ target_zones: ['us-east-1a'], worker_zones: ['us-east-1d'] }} />)

    const tag = screen.getByText('other zone')
    expect(tag.getAttribute('title')).toBe('Workers in a zone the cluster is not in (workers us-east-1d, cluster us-east-1a)')
  })

  it('shows unknown for an old run', () => {
    render(<ZoneTag run={{}} />)

    expect(screen.getByText('unknown').getAttribute('title')).toBe('Zones unknown')
  })
})
