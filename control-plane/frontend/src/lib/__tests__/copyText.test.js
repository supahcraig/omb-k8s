import { describe, it, expect, vi, afterEach } from 'vitest'
import { copyText } from '../copyText.js'

function setClipboard(value) {
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value })
}

afterEach(() => {
  setClipboard(undefined)
  delete document.execCommand
})

describe('copyText', () => {
  it('uses the clipboard when the page has one', async () => {
    const writeText = vi.fn(async () => {})
    setClipboard({ writeText })

    expect(await copyText('10.0.2.0/24')).toBe(true)
    expect(writeText).toHaveBeenCalledWith('10.0.2.0/24')
  })

  // The UI is served over plain HTTP, where browsers provide no navigator.clipboard.
  it('falls back to a hidden textarea on a plain HTTP page', async () => {
    setClipboard(undefined)
    let selected = null
    document.execCommand = vi.fn(() => {
      selected = document.querySelector('textarea').value
      return true
    })

    expect(await copyText('10.0.2.0/24')).toBe(true)
    expect(document.execCommand).toHaveBeenCalledWith('copy')
    expect(selected).toBe('10.0.2.0/24')
    expect(document.querySelector('textarea')).toBeNull()
  })

  it('falls back when the clipboard refuses', async () => {
    setClipboard({ writeText: vi.fn(async () => { throw new Error('denied') }) })
    document.execCommand = vi.fn(() => true)

    expect(await copyText('x')).toBe(true)
  })

  it('reports failure when nothing works', async () => {
    setClipboard(undefined)
    document.execCommand = vi.fn(() => { throw new Error('unsupported') })

    expect(await copyText('x')).toBe(false)
  })
})
