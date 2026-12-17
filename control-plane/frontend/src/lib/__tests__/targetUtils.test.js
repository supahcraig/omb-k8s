import { describe, it, expect, beforeEach } from 'vitest'
import {
  LAST_TARGET_KEY, pickDefaultTargetId, readLastTargetId, rememberTargetId, parseZones, formatZones,
} from '../targetUtils.js'

const alpha = { id: 1, name: 'alpha' }
const beta  = { id: 2, name: 'beta' }

describe('pickDefaultTargetId', () => {
  it('uses the remembered target when it still exists', () => {
    expect(pickDefaultTargetId([alpha, beta], 2)).toBe(2)
  })

  it('ignores a remembered target that has been deleted', () => {
    expect(pickDefaultTargetId([alpha, beta], 9)).toBe(null)
  })

  it('uses the only target when nothing is remembered', () => {
    expect(pickDefaultTargetId([alpha], null)).toBe(1)
    expect(pickDefaultTargetId([alpha], 9)).toBe(1)
  })

  it('picks nothing when there are several and none is remembered', () => {
    expect(pickDefaultTargetId([alpha, beta], null)).toBe(null)
  })

  it('picks nothing when there are no targets', () => {
    expect(pickDefaultTargetId([], 1)).toBe(null)
    expect(pickDefaultTargetId(undefined, 1)).toBe(null)
  })
})

describe('remembering the last target', () => {
  beforeEach(() => localStorage.clear())

  it('round-trips through localStorage', () => {
    rememberTargetId(7)
    expect(localStorage.getItem(LAST_TARGET_KEY)).toBe('7')
    expect(readLastTargetId()).toBe(7)
  })

  it('is null when nothing or junk is stored', () => {
    expect(readLastTargetId()).toBe(null)
    localStorage.setItem(LAST_TARGET_KEY, 'not-a-number')
    expect(readLastTargetId()).toBe(null)
  })
})

describe('zones', () => {
  it('parses free text separated by commas or spaces', () => {
    expect(parseZones(' us-east-1a, us-east-1b  us-east-1c,')).toEqual(['us-east-1a', 'us-east-1b', 'us-east-1c'])
    expect(parseZones('')).toEqual([])
  })

  it('formats for display, with a dash when empty', () => {
    expect(formatZones(['us-east-1a', 'us-east-1b'])).toBe('us-east-1a, us-east-1b')
    expect(formatZones([])).toBe('—')
    expect(formatZones(undefined)).toBe('—')
  })
})
