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

/** An answer as plain text, for copying into an email or chat: no source numbers and no markup. */
export const plainText = (answer: string) => answer
  .replace(/(?:[ \t]*\[\d+\])+/g, '').replace(/\*\*([^*]+)\*\*/g, '$1').replace(/^#{1,4}\s+/gm, '').replace(/`/g, '').trim()

/** Text before, inside and after a quote, or null when it is not there. Spacing may differ. */
export function splitAt(text: string, quote: string): [string, string, string] | null {
  const words = quote.trim().split(/\s+/).map(word => word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
  const found = words[0] ? new RegExp(words.join('\\s+')).exec(text) : null
  return found && [text.slice(0, found.index), found[0], text.slice(found.index + found[0].length)]
}

/** True when every typed word appears in the name. */
export const matches = (name: string, typed: string) =>
  typed.toLowerCase().split(/\s+/).every(word => name.toLowerCase().includes(word))

const ARABIC_LETTERS = /[\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff\ufb50-\ufdff\ufe70-\ufeff]/g

/** Reading direction by most of the letters. dir="auto" looks at the first letter only, so an Urdu sentence that
 *  starts with an English name was laid out from left to right. Urdu often holds English words, so a third is enough. */
export function direction(text: string): 'rtl' | 'ltr' {
  const urdu = text.match(ARABIC_LETTERS)?.length ?? 0
  const latin = text.match(/[a-z]/gi)?.length ?? 0
  return urdu > 0 && urdu * 2 >= latin ? 'rtl' : 'ltr'
}
