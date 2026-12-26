/** The few text forms the answering model uses. Parsed into data, so no HTML from an answer ever runs. */
export type Inline = { kind: 'text' | 'bold'; text: string } | { kind: 'cite'; number: number }
export type Block =
  | { kind: 'p' | 'h'; lines: Inline[][] }
  | { kind: 'ul' | 'ol'; items: Inline[][] }
  | { kind: 'table'; head: Inline[][]; rows: Inline[][][] }

export function inline(text: string): Inline[] {
  return text.split(/(\*\*[^*]+\*\*|\[\d+\])/).filter(Boolean).map((part): Inline => {
    const cite = /^\[(\d+)\]$/.exec(part)
    if (cite) return { kind: 'cite', number: Number(cite[1]) }
    if (/^\*\*[^*]+\*\*$/.test(part)) return { kind: 'bold', text: part.slice(2, -2) }
    return { kind: 'text', text: part.replace(/`/g, '') }
  })
}

const cells = (line: string) => line.replace(/^\||\|$/g, '').split('|').map(cell => cell.trim())

export function parse(answer: string): Block[] {
  const blocks: Block[] = []
  let open = false // false after an empty line: the next line starts a new paragraph
  for (const raw of answer.split('\n')) {
    const line = raw.trim()
    const last = blocks.at(-1)
    if (!line) { open = false; continue }
    const heading = /^#{1,4}\s+(.*)/.exec(line)
    const bullet = /^[-*•]\s+(.*)/.exec(line)
    const number = /^\d+[.)]\s+(.*)/.exec(line)
    if (/^\|.*\|$/.test(line)) {
      if (cells(line).every(cell => /^:?-+:?$/.test(cell))) continue
      const row = cells(line).map(inline)
      if (last?.kind === 'table') last.rows.push(row)
      else blocks.push({ kind: 'table', head: row, rows: [] })
    } else if (heading) blocks.push({ kind: 'h', lines: [inline(heading[1])] })
    else if (bullet || number) {
      const kind = bullet ? 'ul' : 'ol'
      const item = inline((bullet ?? number)![1])
      if (last?.kind === kind) last.items.push(item)
      else blocks.push({ kind, items: [item] })
    } else if (open && last?.kind === 'p') last.lines.push(inline(line))
    else blocks.push({ kind: 'p', lines: [inline(line)] })
    open = !heading
  }
  return blocks
}
