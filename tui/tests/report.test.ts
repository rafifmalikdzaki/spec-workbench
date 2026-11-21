import { expect, test } from 'bun:test'
import { impactLines } from '../src/report'

test('shows process reasons, checks and unresolved mappings', () => {
  const lines = impactLines({
    processes: { preprocessing: ['study.py'] },
    checks: { preprocessing: ['pytest'] },
    unmapped: ['new.py'],
    diagrams: { activity: ['split'] },
  })
  expect(lines).toEqual(['preprocessing', '  study.py', '  Check · pytest', 'Unmapped', '  new.py', 'Diagrams', '  activity'])
})
