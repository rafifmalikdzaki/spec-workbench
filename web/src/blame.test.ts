// @vitest-environment jsdom
import { expect, test } from 'vitest'
import { parseBlame, redactEmails } from './blame'

const line = (sha: string, original: number, final: number, extra = '') =>
  `${sha} ${original} ${final}${extra ? ' ' + extra : ''}`

function porcelain(sha: string, final: number, name = 'Researcher') {
  return [
    line(sha, final, final, '3'), `author ${name}`, 'author-mail <researcher@research-lab.example>',
    'author-time 1795251877', 'author-tz +0700', `committer ${name}`,
    'committer-mail <researcher@research-lab.example>', 'committer-time 1795251877',
    'committer-tz +0700', 'summary Bootstrap the design sources', 'filename docs/spec.md',
    '\tauthorship 100', `\tline ${final}`,
  ].join('\n')
}

test('blame parser folds a same-commit run into one group and drops the e-mail', () => {
  const sha = 'a'.repeat(40)
  const groups = parseBlame([1, 2, 3].map(step => porcelain(sha, step)).join('\n'))
  expect(groups).toHaveLength(1)
  expect(groups[0].lines).toEqual([{ start: 1, end: 3 }])
  expect(groups[0].author).toBe('Researcher')
  expect(JSON.stringify(groups)).not.toMatch(/@/)
})

test('blame parser keeps a commit whose metadata repeats only once', () => {
  const sha = 'b'.repeat(40)
  const groups = parseBlame([
    porcelain(sha, 1), line(sha, 2, 2), '\tsecond line', line(sha, 3, 3), '\tthird line',
  ].join('\n'))
  expect(groups).toEqual([{ commit: sha, author: 'Researcher', time: 1795251877, lines: [{ start: 1, end: 3 }] }])
})

test('blame parser starts a new group when the commit changes and returns to a seen one', () => {
  const first = 'c'.repeat(40)
  const second = 'd'.repeat(40)
  const groups = parseBlame([porcelain(first, 1), porcelain(second, 2, 'Reviewer'), porcelain(first, 3)].join('\n'))
  expect(groups.map(group => [group.commit, group.author, group.lines])).toEqual([
    [first, 'Researcher', [{ start: 1, end: 1 }]],
    [second, 'Reviewer', [{ start: 2, end: 2 }]],
    [first, 'Researcher', [{ start: 3, end: 3 }]],
  ])
})

test('blame parser reads no key from a blamed line that looks like a header', () => {
  const groups = parseBlame([porcelain('e'.repeat(40), 1), '\tauthor-mail <leak@research-lab.example>'].join('\n'))
  expect(groups[0].author).toBe('Researcher')
  expect(JSON.stringify(groups)).not.toMatch(/@/)
})

test('blame parser returns nothing for empty or unreadable output', () => {
  expect(parseBlame('')).toEqual([])
  expect(parseBlame('<html>not porcelain</html>')).toEqual([])
})

test('redaction replaces an address and leaves an author name alone', () => {
  expect(redactEmails('author-mail <malikdzaki16@gmail.example>')).toBe('author-mail [email removed]')
  expect(redactEmails('author dzakirm')).toBe('author dzakirm')
})
