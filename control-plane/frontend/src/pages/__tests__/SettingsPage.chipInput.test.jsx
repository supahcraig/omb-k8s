import { describe, it, expect, vi } from 'vitest'
import { render, fireEvent } from '@testing-library/react'
import { ChipInput } from '../SettingsPage.jsx'

describe('ChipInput', () => {
  it('turns a pasted comma-separated list into one chip per broker', () => {
    const onChange = vi.fn()
    const { container } = render(<ChipInput values={['a:9092']} onChange={onChange} />)

    fireEvent.paste(container.querySelector('input'), {
      clipboardData: { getData: () => '10.3.0.13:31100,10.3.0.14:31100, 10.3.0.12:31100' },
    })

    expect(onChange).toHaveBeenCalledWith(
      ['a:9092', '10.3.0.13:31100', '10.3.0.14:31100', '10.3.0.12:31100'])
  })

  it('splits a typed list when Enter is pressed', () => {
    const onChange = vi.fn()
    const { container } = render(<ChipInput values={[]} onChange={onChange} />)
    const input = container.querySelector('input')

    fireEvent.change(input, { target: { value: 'a:9092 b:9092' } })
    fireEvent.keyDown(input, { key: 'Enter' })

    expect(onChange).toHaveBeenCalledWith(['a:9092', 'b:9092'])
  })
})
