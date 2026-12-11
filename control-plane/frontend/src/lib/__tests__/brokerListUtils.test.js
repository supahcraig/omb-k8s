import { describe, it, expect } from 'vitest'
import { addBrokers } from '../brokerListUtils.js'

describe('addBrokers', () => {
  it('splits a pasted comma-separated list into individual brokers', () => {
    expect(addBrokers([], '10.3.0.13:31100,10.3.0.14:31100,10.3.0.12:31100'))
      .toEqual(['10.3.0.13:31100', '10.3.0.14:31100', '10.3.0.12:31100'])
  })

  it('accepts spaces and newlines as separators', () => {
    expect(addBrokers([], 'a:9092, b:9092\nc:9092  d:9092'))
      .toEqual(['a:9092', 'b:9092', 'c:9092', 'd:9092'])
  })

  it('appends to the existing brokers', () => {
    expect(addBrokers(['a:9092'], 'b:9092')).toEqual(['a:9092', 'b:9092'])
  })

  it('skips brokers that are already present or repeated in the input', () => {
    expect(addBrokers(['a:9092'], 'a:9092,b:9092,b:9092')).toEqual(['a:9092', 'b:9092'])
  })

  it('ignores empty entries from stray separators', () => {
    expect(addBrokers(['a:9092'], ' ,, ')).toEqual(['a:9092'])
  })
})
