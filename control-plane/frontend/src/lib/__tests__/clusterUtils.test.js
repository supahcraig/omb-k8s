import { describe, it, expect } from 'vitest'
import { workerZones } from '../clusterUtils.js'

describe('workerZones', () => {
  it('lists the distinct zones of worker pods, sorted', () => {
    const pods = [
      { name: 'omb-worker-1', zone: 'us-east-1b' },
      { name: 'omb-worker-0', zone: 'us-east-1a' },
      { name: 'omb-worker-2', zone: 'us-east-1a' },
    ]
    expect(workerZones(pods)).toEqual(['us-east-1a', 'us-east-1b'])
  })

  it('ignores pods that are not workers', () => {
    const pods = [
      { name: 'omb-worker-0', zone: 'us-east-1a' },
      { name: 'omb-control-plane-557476f7b9-67sb5', zone: 'us-east-1b' },
      { name: 'omb-grafana-54fd8dff8-rs9jb', zone: 'us-east-1b' },
    ]
    expect(workerZones(pods)).toEqual(['us-east-1a'])
  })

  it('ignores workers whose zone is unknown', () => {
    const pods = [
      { name: 'omb-worker-0', zone: null },
      { name: 'omb-worker-1' },
      { name: 'omb-worker-2', zone: 'us-east-1a' },
    ]
    expect(workerZones(pods)).toEqual(['us-east-1a'])
  })

  it('includes workers in named pools', () => {
    const pods = [
      { name: 'omb-worker-0', zone: 'us-east-1a' },
      { name: 'omb-worker-pool-b-0', zone: 'us-east-1c' },
    ]
    expect(workerZones(pods)).toEqual(['us-east-1a', 'us-east-1c'])
  })
})
