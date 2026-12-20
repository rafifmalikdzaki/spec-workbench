import type { BoardSummary, Card, Session } from './workspace'

export const openRefLabel = (ref: string) =>
  ref.startsWith('board:') ? 'Open board' : ref.startsWith('review:') ? 'Open pinned review' : 'Open design artifact'

export const reviewStatusLabel = (status: string) =>
  status === 'open' ? 'In review' : status === 'approved' ? 'Approved' : status.replaceAll('_', ' ')

export function refSummary(ref: string, session: Session | undefined, linked?: BoardSummary) {
  if (ref.startsWith('board:')) {
    return linked
      ? `${linked.kind === 'master' ? 'Master board' : 'Study board'} · revision ${linked.revision}`
      : 'Linked study board'
  }
  if (ref.startsWith('review:')) return 'Pinned design review'
  if (!ref.startsWith('artifact:') || !session?.manifest) return ''
  const id = ref.slice('artifact:'.length)
  if (id === 'protocol') return 'Research protocol · docs/protocol.md'
  const process = session.manifest.processes[id] as Record<string, unknown> | undefined
  if (process) return typeof process.path === 'string' ? process.path : id
  const diagram = session.manifest.diagrams[id] as Record<string, unknown> | undefined
  if (diagram) return typeof diagram.path === 'string' ? diagram.path : id
  return id
}

export function artifactStatusChip(session: Session | undefined, item: Card, hasPinnedReview: boolean) {
  if (hasPinnedReview || !item.ref?.startsWith('artifact:')) return ''
  const status = session?.artifact_status?.[item.ref.slice(9)]
  if (!status) return ''
  return status.review ? 'Review needed' : status.affected ? 'Affected' : status.repro_status === 'passed' ? 'Verified' : ''
}
