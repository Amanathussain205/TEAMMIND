import { expect, test } from 'vitest'
import { readLines } from './api'
import { inline, parse } from './markdown'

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
