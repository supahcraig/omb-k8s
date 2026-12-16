import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import DriverForm from '../DriverForm.jsx'

const alpha = { id: 1, name: 'alpha', cluster: { mode: 'self-hosted', bootstrap_servers: 'alpha-broker:9092' } }
const beta  = {
  id: 2, name: 'beta',
  cluster: {
    mode: 'self-hosted', bootstrap_servers: 'beta-broker:9092',
    sasl_enabled: true, sasl_mechanism: 'SCRAM-SHA-256', sasl_username: 'bench', sasl_password: 's3cret',
  },
}

function form(target, onChange) {
  return <MemoryRouter><DriverForm target={target} onChange={onChange} /></MemoryRouter>
}
const lastYaml = fn => fn.mock.calls.at(-1)[0]

describe('DriverForm and the selected target', () => {
  it('builds the common config from the selected target', () => {
    const onChange = vi.fn()
    render(form(alpha, onChange))

    expect(lastYaml(onChange)).toContain('bootstrap.servers=alpha-broker:9092')
    expect(screen.getByText('alpha-broker:9092')).toBeTruthy()
  })

  it('rebuilds the common config when the selection changes', () => {
    const onChange = vi.fn()
    const { rerender } = render(form(alpha, onChange))

    rerender(form(beta, onChange))

    const yaml = lastYaml(onChange)
    expect(yaml).toContain('bootstrap.servers=beta-broker:9092')
    expect(yaml).not.toContain('alpha-broker')
    expect(yaml).toContain('sasl.mechanism=SCRAM-SHA-256')
    expect(yaml).toContain('password="s3cret"')
  })

  it('has no common config and points at Targets when nothing is selected', () => {
    const onChange = vi.fn()
    render(form(null, onChange))

    expect(lastYaml(onChange)).not.toContain('bootstrap.servers')
    expect(screen.getByRole('link', { name: /targets/i }).getAttribute('href')).toBe('/targets')
  })
})
