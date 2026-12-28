import { expect, test } from 'vitest'
import { readLines } from './api'
import { direction, inline, matches, parse, plainText, splitAt } from './markdown'

test('citations, bold text and unknown HTML stay plain data', () => {
  expect(inline('Costs **6,000** [1][2] <b>x</b>')).toEqual([
    { kind: 'text', text: 'Costs ' }, { kind: 'bold', text: '6,000' }, { kind: 'text', text: ' ' },
    { kind: 'cite', number: 1 }, { kind: 'cite', number: 2 }, { kind: 'text', text: ' <b>x</b>' }])
})

test('an email keeps its lines and paragraphs', () => {
  const blocks = parse('**Subject:** Hello\n\nDear team,\nThank you.\n\n- One\n- Two\n\n1. First')
  expect(blocks.map(b => b.kind)).toEqual(['p', 'p', 'ul', 'ol'])
  expect(blocks[1]).toMatchObject({ lines: [[{ text: 'Dear team,' }], [{ text: 'Thank you.' }]] })
})

test('a copied answer has no marks', () => {
  expect(plainText('## Plan\n**Pro** costs 6,000 [1][2].\n- One [3]')).toBe('Plan\nPro costs 6,000.\n- One')
})

test('a quote is found with different spacing and with special characters', () => {
  expect(splitAt('It costs  (PKR) 6,000. Yes', 'costs (PKR) 6,000.')).toEqual(['It ', 'costs  (PKR) 6,000.', ' Yes'])
  expect(splitAt('Nothing here', 'costs')).toBeNull()
})

test('quick search needs every word, in any order', () => {
  expect(matches('Green Valley Superstore Notes', 'notes green')).toBe(true)
  expect(matches('Green Valley Superstore Notes', 'green mart')).toBe(false)
})

test('a table loses its separator row', () => {
  expect(parse('| Plan | Price |\n|---|:--:|\n| Pro | 6,000 |')).toMatchObject([{ kind: 'table', rows: [[[{ text: 'Pro' }], [{ text: '6,000' }]]] }])
})

test('lines split over packets, even inside an Urdu letter, are put together', async () => {
  const bytes = new TextEncoder().encode('{"text":"قیمت"}\n{"a":1}')
  const stream = new ReadableStream<Uint8Array>({ start(c) { for (const byte of bytes) c.enqueue(new Uint8Array([byte])); c.close() } })
  const lines: string[] = []
  for await (const line of readLines(stream)) lines.push(line)
  expect(lines).toEqual(['{"text":"قیمت"}', '{"a":1}'])
})

test('the reading direction goes by most of the letters, not by the first one', () => {
  expect(direction('TEST app ہر منگل کو ریلیز ہوتی ہے۔')).toBe('rtl')
  expect(direction('آزمائش 14 دن کی ہے')).toBe('rtl')
  expect(direction('The word آزمائش means a free trial.')).toBe('ltr')
  expect(direction('14 / 30')).toBe('ltr')
})
