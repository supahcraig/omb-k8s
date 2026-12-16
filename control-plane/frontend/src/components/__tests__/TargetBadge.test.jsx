import { describe, it, expect } from 'vitest'
import { render } from '@testing-library/react'
import TargetBadge from '../TargetBadge.jsx'

describe('TargetBadge', () => {
  it('shows the target name', () => {
    expect(render(<TargetBadge name="alpha" />).container.textContent).toBe('Target: alpha')
  })

  it('shows a dash for a run with no target', () => {
    expect(render(<TargetBadge name={null} />).container.textContent).toBe('Target: —')
  })
})
