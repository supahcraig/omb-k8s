import { describe, it, expect } from 'vitest'
import { workerZones, poolWorkerZones } from '../clusterUtils.js'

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

describe('poolWorkerZones', () => {
  const pods = [
    { name: 'omb-worker-0', zone: 'us-east-1a' },
    { name: 'omb-worker-1', zone: 'us-east-1b' },
    { name: 'omb-worker-pool-ab12cd34-0', zone: 'us-east-1c' },
    { name: 'omb-worker-pool-ab12cd34-1', zone: 'us-east-1c' },
  ]

  it('counts only the default pool workers for the default pool', () => {
    expect(poolWorkerZones(pods, { statefulset_name: 'omb-worker', replicas: 2 })).toEqual(['us-east-1a', 'us-east-1b'])
  })

  it("counts only a named pool's own workers", () => {
    expect(poolWorkerZones(pods, { statefulset_name: 'omb-worker-pool-ab12cd34', replicas: 2 })).toEqual(['us-east-1c'])
  })

  it('is unknown when any of the pool workers has no known zone', () => {
    expect(poolWorkerZones(pods, { statefulset_name: 'omb-worker', replicas: 3 })).toEqual([])
    expect(poolWorkerZones([{ name: 'omb-worker-0', zone: null }], { statefulset_name: 'omb-worker', replicas: 1 })).toEqual([])
  })

  it('is unknown without a pool', () => {
    expect(poolWorkerZones(pods, null)).toEqual([])
    expect(poolWorkerZones(pods, { statefulset_name: 'omb-worker', replicas: 0 })).toEqual([])
  })
})
