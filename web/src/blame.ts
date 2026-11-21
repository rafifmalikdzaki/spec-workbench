// git blame --line-porcelain, reduced to what the History tab may show. The
// porcelain carries author-mail and committer-mail; neither reaches the UI.
export type Attribution = {
  commit: string
  author: string
  time: number
  lines: { start: number; end: number }[]
}

const REDACTED = '[email removed]'
const EMAIL = /[^\s<>()[\]{}"',;:]+@[^\s<>()[\]{}"',;:]+/g
const HEADER = /^([0-9a-f]{40}) [0-9]{1,9} [0-9]{1,9}(?: [0-9]{1,9})?$/
const UNKNOWN = 'Unknown author'

export function redactEmails(text: string) {
  return text.replace(EMAIL, REDACTED).replace(/<\[email removed\]>/g, REDACTED)
}

export function parseBlame(porcelain: string): Attribution[] {
  const authors = new Map<string, string>()
  const times = new Map<string, number>()
  const groups: Attribution[] = []
  let commit = ''
  for (const line of porcelain.split('\n')) {
    const header = HEADER.exec(line)
    if (header) {
      commit = header[1]
      const lineNumber = Number(line.split(' ')[2])
      const last = groups[groups.length - 1]
      if (last && last.commit === commit && last.lines[last.lines.length - 1].end === lineNumber - 1) {
        last.lines[last.lines.length - 1].end = lineNumber
      } else {
        groups.push({ commit, author: '', time: 0, lines: [{ start: lineNumber, end: lineNumber }] })
      }
      continue
    }
    // The blamed text follows a tab and can read like any header key, so it
    // is skipped before a key is read.
    if (!commit || line.startsWith('\t') || !line.includes(' ')) continue
    const key = line.slice(0, line.indexOf(' '))
    const value = line.slice(line.indexOf(' ') + 1)
    if (key === 'author') authors.set(commit, redactEmails(value) || (authors.get(commit) ?? ''))
    if (key === 'author-mail' && !authors.get(commit)) authors.set(commit, UNKNOWN)
    if (key === 'author-time') times.set(commit, Number(value) || 0)
  }
  return groups.map(({ commit, lines }) => ({
    commit,
    lines,
    author: authors.get(commit) || UNKNOWN,
    time: times.get(commit) ?? 0,
  }))
}
