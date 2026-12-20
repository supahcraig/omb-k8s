import { describe, it, expect } from 'vitest'
import { runZones, crossZoneNote } from '../runZones.js'

const THREE = ['us-east-1a', 'us-east-1b', 'us-east-1c']

describe('runZones', () => {
  it('workers and cluster in the same single zone', () => {
    const z = runZones(['us-east-1a'], ['us-east-1a'])
    expect(z.kind).toBe('same-zone')
    expect(z.summary).toBe('Workers and cluster in the same zone (us-east-1a)')
    expect(z.short).toBe('same zone')
  })

  it("workers in one of the cluster's three zones", () => {
    const z = runZones(THREE, ['us-east-1b'])
    expect(z.kind).toBe('one-of-cluster-zones')
    expect(z.summary).toBe("Workers in one of the cluster's 3 zones (us-east-1b)")
    expect(z.short).toBe('1 of 3 zones')
  })

  it('workers in a zone the cluster is not in', () => {
    const z = runZones(['us-east-1a'], ['us-east-1d'])
    expect(z.kind).toBe('outside')
    expect(z.summary).toBe('Workers in a zone the cluster is not in (workers us-east-1d, cluster us-east-1a)')
    expect(z.short).toBe('other zone')
  })

  it('workers spread over more than one zone', () => {
    const z = runZones(THREE, ['us-east-1a', 'us-east-1b'])
    expect(z.kind).toBe('spread')
    expect(z.summary).toBe('Workers spread over 2 zones (us-east-1a, us-east-1b)')
    expect(z.short).toBe('workers spread')
  })

  it('spread wins even when the cluster is in one zone', () => {
    expect(runZones(['us-east-1a'], ['us-east-1a', 'us-east-1b']).kind).toBe('spread')
  })

  it.each([
    [null, ['us-east-1a']],
    [['us-east-1a'], null],
    [[], ['us-east-1a']],
    [['us-east-1a'], []],
    [undefined, undefined],     // a run from before zones were recorded
  ])('unknown when either side is missing (%j, %j)', (target, workers) => {
    const z = runZones(target, workers)
    expect(z.kind).toBe('unknown')
    expect(z.summary).toBe('Zones unknown')
    expect(z.short).toBe('unknown')
  })
})

describe('crossZoneNote', () => {
  it('says nothing when the workers are in the cluster zone, or one of them', () => {
    expect(crossZoneNote(['us-east-1a'], ['us-east-1a'])).toBeNull()
    expect(crossZoneNote(THREE, ['us-east-1c'])).toBeNull()
  })

  it('says nothing when either side is unknown', () => {
    expect(crossZoneNote([], ['us-east-1a', 'us-east-1b'])).toBeNull()
    expect(crossZoneNote(['us-east-1a'], [])).toBeNull()
  })

  it("uses the Cluster page's wording for spread workers", () => {
    expect(crossZoneNote(THREE, ['us-east-1a', 'us-east-1b'])).toBe(
      'Workers are spread across 2 zones (us-east-1a, us-east-1b). Latency results will include cross-zone traffic.'
    )
  })

  it('says when the workers are in a zone the cluster is not in', () => {
    expect(crossZoneNote(['us-east-1a'], ['us-east-1d'])).toBe(
      'Workers are in us-east-1d, a zone the cluster is not in (us-east-1a). Latency results will include cross-zone traffic.'
    )
  })
})
