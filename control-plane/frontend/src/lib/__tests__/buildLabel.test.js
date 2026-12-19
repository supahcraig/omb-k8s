import { describe, it, expect } from 'vitest'
import { buildLabel } from '../buildLabel.js'

const SHA = '689fbf7d1c2e3f4a5b6c7d8e9f0a1b2c3d4e5f60'
const BUILT = '2026-12-18T23:59:14Z'

describe('buildLabel', () => {
  it('reads a release as its version and short commit', () => {
    expect(buildLabel({ version: '1.4.0', commit: SHA, built: BUILT }).label).toBe('v1.4.0 · 689fbf7')
  })

  it('reads a commit after a release as its version, without the commit twice', () => {
    expect(buildLabel({ version: '1.4.0+689fbf7', commit: SHA, built: BUILT }).label).toBe('v1.4.0+689fbf7')
  })

  it('reads a local build as its version', () => {
    expect(buildLabel({ version: '1.4.0+689fbf7.local.dirty', commit: SHA, built: BUILT }).label)
      .toBe('v1.4.0+689fbf7.local.dirty')
  })

  it('reads dev as a dev build', () => {
    expect(buildLabel({ version: 'dev', commit: '', built: '' }).label).toBe('dev build')
  })

  it('puts the full version, full commit and build time in the tooltip', () => {
    const { title } = buildLabel({ version: '1.4.0', commit: SHA, built: BUILT })
    expect(title).toContain('1.4.0')
    expect(title).toContain(SHA)
    expect(title).toContain(BUILT)
  })

  it('leaves out what a dev build does not have', () => {
    expect(buildLabel({ version: 'dev', commit: '', built: '' }).title).toBe('Control plane dev')
  })

  it('gives nothing without an answer', () => {
    expect(buildLabel(undefined)).toBeNull()
    expect(buildLabel({})).toBeNull()
  })
})
