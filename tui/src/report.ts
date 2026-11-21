export type Impact = {
  processes: Record<string, string[]>
  checks: Record<string, string[]>
  diagrams: Record<string, string[]>
  unmapped: string[]
}

export function impactLines(report: Impact): string[] {
  const lines = Object.entries(report.processes).flatMap(([id, reasons]) => [
    id,
    ...reasons.map(reason => '  ' + reason),
    ...(report.checks[id] ?? []).map(check => '  Check · ' + check),
  ])
  if (report.unmapped.length) lines.push('Unmapped', ...report.unmapped.map(path => '  ' + path))
  const diagrams = Object.keys(report.diagrams)
  if (diagrams.length) lines.push('Diagrams', ...diagrams.map(id => '  ' + id))
  return lines.length ? lines : ['No research impact detected.']
}
