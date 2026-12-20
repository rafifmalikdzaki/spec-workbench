import { useEffect, useRef, useState, type FormEvent } from 'react'
import { confirm } from '@ui-sdk/react/alert-dialog'
import { Button } from '@ui-sdk/react/button'
import { Checkbox, CheckboxIndicator } from '@ui-sdk/react/checkbox'
import { Dialog, DialogClose, DialogContent, DialogTitle, DialogTrigger } from '@ui-sdk/react/dialog'
import { Field, FieldDescription, FieldLabel } from '@ui-sdk/react/field'
import { Input } from '@ui-sdk/react/input'
import { Progress, ProgressIndicator, ProgressLabel, ProgressTrack, ProgressValue } from '@ui-sdk/react/progress'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@ui-sdk/react/select'
import { Textarea } from '@ui-sdk/react/textarea'
import { toast } from '@ui-sdk/react/toast'
import { Diagram } from './App'

type Actor = { id: string; role: string; verified: boolean }
type Item = { id: string; title: string; kind: string; text: string; ref?: string }
type Board = { id: string; title: string; revision: number; items: Item[] }
type Check = { id: string; label: string }
type Summary = { id: string; title: string; status: 'open' | 'approved'; board_revision: number }
type Entry = { body: string; actor: Actor; at: string }
type Reference = { available?: boolean; source?: string; path?: string; title?: string; digest?: string; hash?: string; kind?: string }
type Review = {
  id: string
  digest: string
  status: Summary['status']
  revision: number
  snapshot: {
    board: Board & { references: Record<string, Reference> }
    title: string
    objective: string
    rationale: string
    owner: string
    author: Actor
    results: string
    reviewers: string[]
    checklist: Check[]
    review_kind: 'design' | 'results'
    evidence: string[]
    predecessor: string | null
  }
  comments: (Entry & { id: string; item_id: string | null })[]
  judgments: { check_id: string; passed: boolean; reason: string; actor: Actor }[]
  blockers: (Entry & {
    id: string
    check_id: string
    response: Entry | null
    resolution: Entry | null
  })[]
  approvals: { actor: Actor; at: string; digest: string }[]
  events: { kind: string; op_id: string; actor: Actor; at: string }[]
}
type Props = { boardId: string; token: string; actor: Actor; initialReviewId?: string; active?: boolean }
type Judgment = Review['judgments'][number]
type ReviewProgress = {
  phase: 'judging' | 'blocked' | 'approved'
  role: 'reviewer' | 'author' | 'owner' | 'viewer'
  canJudge: boolean
  canApprove: boolean
  myPassed: number
  total: number
  allJudged: boolean
  openBlockers: number
  next: string
}
type Operation =
  | { kind: 'comment'; body: string; item_id?: string }
  | { kind: 'judge'; check_id: string; passed: boolean; reason?: string }
  | { kind: 'block'; check_id: string; body: string }
  | { kind: 'respond' | 'resolve'; blocker_id: string; body: string }
  | { kind: 'approve'; digest: string }

class ReviewRequestError extends Error {}

async function request<T>(path: string, token: string, body?: object): Promise<T> {
  const response = await fetch(path, {
    method: body ? 'POST' : 'GET',
    headers: { 'X-Workbench-Token': token, ...(body ? { 'Content-Type': 'application/json' } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  })
  const payload = await response.json()
  if (!response.ok) throw new ReviewRequestError(payload.error || 'Review request failed.')
  return payload
}

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : 'Review request failed.'
}

function lines(value: FormDataEntryValue | null) {
  return String(value ?? '').split('\n').map(part => part.trim()).filter(Boolean)
}

function latestJudgment(review: Review, checkId: string, reviewer: string) {
  return review.judgments.find(entry => entry.check_id === checkId && entry.actor.id === reviewer)
}

function reviewProgress(review: Review, actor: Actor): ReviewProgress {
  const snapshot = review.snapshot
  const isReviewer = snapshot.reviewers.includes(actor.id)
  const isAuthor = snapshot.author.id === actor.id
  const isOwner = snapshot.owner === actor.id
  const canJudge = review.status === 'open' && isReviewer && !isAuthor
  const total = snapshot.checklist.length
  const myPassed = snapshot.checklist.filter(check => latestJudgment(review, check.id, actor.id)?.passed).length
  const signed = new Set(review.approvals.map(approval => approval.actor.id))
  // The backend approves on one reviewer's judgments, so "judged" means every
  // check has a passing judgment from someone, not from everyone.
  const allJudged = snapshot.checklist.every(check =>
    review.judgments.some(judgment => judgment.check_id === check.id && judgment.passed))
  const openBlockers = review.blockers.filter(blocker => !blocker.resolution).length
  const canApprove = canJudge && myPassed === total && openBlockers === 0
  const phase = review.status === 'approved' ? 'approved' : openBlockers ? 'blocked' : 'judging'
  const role = isReviewer ? 'reviewer' : isAuthor ? 'author' : isOwner ? 'owner' : 'viewer'
  let next: string
  if (phase === 'approved') {
    next = `Approved by ${review.approvals.map(approval => approval.actor.id).join(', ')}. This snapshot is signed.`
  } else if (openBlockers) {
    const blocker = review.blockers.find(entry => !entry.resolution)!
    const label = snapshot.checklist.find(check => check.id === blocker.check_id)?.label ?? blocker.check_id
    if (!blocker.response) next = `Waiting on ${snapshot.owner} (decision owner) to respond to the blocker on “${label}”.`
    else if (isReviewer && blocker.response.actor.id !== actor.id)
      next = `Your turn: verify ${blocker.response.actor.id}'s response to the blocker on “${label}”.`
    else next = `Waiting on a reviewer other than ${blocker.response.actor.id} to verify the response on “${label}”.`
  } else if (canApprove) {
    next = 'Your turn: approve the pinned snapshot to sign off.'
  } else if (canJudge && myPassed < total) {
    const remaining = total - myPassed
    next = `Your turn: judge ${remaining} remaining ${remaining === 1 ? 'check' : 'checks'}, then sign off.`
  } else if (isReviewer && myPassed === total) {
    next = 'Your judgments are complete. The snapshot is waiting on the other reviewers.'
  } else if (allJudged && snapshot.checklist.every(check =>
    snapshot.reviewers.some(reviewer => latestJudgment(review, check.id, reviewer)?.passed))) {
    next = 'Every check passes. Waiting on a reviewer to sign off.'
  } else {
    const pending = snapshot.reviewers.filter(reviewer =>
      !snapshot.checklist.every(check => latestJudgment(review, check.id, reviewer)?.passed))
    const who = pending.length ? pending.join(', ') : 'assigned reviewers'
    next = signed.size ? `Waiting on ${who} for the remaining checks.` : `Waiting on ${who} to judge and sign off.`
  }
  return { phase, role, canJudge, canApprove, myPassed, total, allJudged, openBlockers, next }
}

function useReviewCommand(token: string) {
  const pending = useRef<Map<string, string>>(new Map())
  async function send<T>(path: string, payload: object): Promise<T> {
    const fingerprint = JSON.stringify([path, payload])
    let operation = pending.current.get(fingerprint)
    if (!operation) {
      operation = crypto.randomUUID()
      pending.current.set(fingerprint, operation)
    }
    try {
      const result = await request<T>(path, token, { ...payload, op_id: operation })
      if (pending.current.get(fingerprint) === operation) pending.current.delete(fingerprint)
      return result
    } catch (error) {
      if (error instanceof ReviewRequestError && pending.current.get(fingerprint) === operation) {
        pending.current.delete(fingerprint)
      }
      throw error
    }
  }
  return send
}

function ReviewEditor({ board, actor, existing, submit }: {
  board: Board; actor: Actor; existing?: Review; submit: (payload: object) => Promise<void>
}) {
  const [selected, setSelected] = useState(() => new Set(existing?.snapshot.board.items.map(item => item.id)))
  const [kind, setKind] = useState<Review['snapshot']['review_kind']>(existing?.snapshot.review_kind ?? 'design')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [owner, setOwner] = useState(existing?.snapshot.owner ?? actor.id)
  const [reviewerText, setReviewerText] = useState(existing?.snapshot.reviewers.join(', ') ?? '')
  const [reviewerTouched, setReviewerTouched] = useState(false)
  const snapshot = existing?.snapshot
  const availableSelection = board.items.filter(item => selected.has(item.id))
  const reviewers = reviewerText.split(/[\s,]+/).filter(Boolean)
  const reviewerProblem = !reviewers.length ? 'Name at least one reviewer.'
    : reviewers.includes(actor.id) ? 'You authored this review, so you cannot review it. Name someone else.'
    : reviewers.includes(owner) ? 'The decision owner cannot also be a reviewer.'
    : new Set(reviewers).size !== reviewers.length ? 'Remove the duplicate reviewer.'
    : ''
  const showReviewerProblem = !!reviewerProblem && (reviewerTouched || !!reviewerText.trim())

  async function pin(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const value = (name: string) => String(form.get(name) ?? '').trim()
    setBusy(true)
    setError('')
    try {
      await submit({
        title: value('title'), objective: value('objective'), rationale: value('rationale'),
        owner: owner.trim(), results: value('results'), review_kind: kind,
        reviewers, evidence: lines(form.get('evidence')),
        checklist: lines(form.get('checklist')), item_ids: availableSelection.map(item => item.id),
        predecessor: existing?.id, expected_revision: board.revision,
      })
    } catch (error) {
      setError(errorMessage(error))
    } finally {
      setBusy(false)
    }
  }

  return <form className="review-form" onSubmit={event => void pin(event)}>
    <div className="review-form-row">
      <Field name="title"><FieldLabel>Review title</FieldLabel><Input required defaultValue={snapshot?.title} placeholder="e.g. Leakage check for grouped split" /></Field>
      <Field><FieldLabel>Review type</FieldLabel>
        <Select value={kind} onValueChange={value => setKind(value === 'results' ? 'results' : 'design')}>
          <SelectTrigger><SelectValue>{kind === 'results' ? 'Results review' : 'Design review'}</SelectValue></SelectTrigger>
          <SelectContent><SelectItem value="design">Design review</SelectItem><SelectItem value="results">Results review</SelectItem></SelectContent>
        </Select>
      </Field>
    </div>
    <div className="review-form-row">
      <Field name="objective"><FieldLabel>Objective</FieldLabel>
        <FieldDescription>What the review must decide, in one sentence.</FieldDescription>
        <Textarea required rows={2} defaultValue={snapshot?.objective} />
      </Field>
      <Field name="rationale"><FieldLabel>Rationale</FieldLabel>
        <FieldDescription>Why this pins now. Optional.</FieldDescription>
        <Textarea rows={2} defaultValue={snapshot?.rationale} />
      </Field>
    </div>
    <div className="review-form-row">
      <Field name="owner"><FieldLabel>Decision owner ID</FieldLabel>
        <FieldDescription>Who answers blockers. Cannot also be a reviewer.</FieldDescription>
        <Input required value={owner} onValueChange={setOwner} />
      </Field>
      <Field name="reviewers" invalid={showReviewerProblem ? true : undefined}><FieldLabel>Reviewer IDs</FieldLabel>
        <FieldDescription>People who judge the checklist and sign off. Comma separated; cannot include you or the decision owner.</FieldDescription>
        <Input required value={reviewerText} onValueChange={value => { setReviewerText(value); setReviewerTouched(true) }}
          placeholder="reviewer, second-reviewer" />
        {showReviewerProblem
          ? <p className="field-hint" role="alert">{reviewerProblem}</p>
          : <FieldDescription>For a second opinion locally, run another loopback session with `--identity NAME`.</FieldDescription>}
      </Field>
    </div>
    <div className="review-form-row">
      <Field name="results">
        <FieldLabel>{kind === 'results' ? 'Observed results' : 'Verification plan'}</FieldLabel>
        <FieldDescription>{kind === 'results' ? 'What the evidence shows. Cite runs from the Evidence tab.' : 'How a reviewer confirms the claim holds.'}</FieldDescription>
        <Textarea required rows={2} defaultValue={snapshot?.results} />
      </Field>
      <Field name="evidence"><FieldLabel>Evidence references, one per line</FieldLabel>
        <FieldDescription>Run IDs or file paths, pinned by content hash. Required for a results review.</FieldDescription>
        <Textarea rows={2} required={kind === 'results'} defaultValue={snapshot?.evidence.join('\n')} />
      </Field>
    </div>
    <div className="review-form-row">
      <fieldset className="review-items">
        <legend>Board items to pin</legend>
        {!board.items.length && <p>Add a board item before opening a review.</p>}
        <div className="review-items-list">
          {board.items.map(item => <label key={item.id} className="review-choice">
            <Checkbox aria-label={item.title || item.id} checked={selected.has(item.id)} onCheckedChange={checked => {
              setSelected(current => {
                const next = new Set(current)
                if (checked) next.add(item.id)
                else next.delete(item.id)
                return next
              })
            }}><CheckboxIndicator aria-hidden="true">✓</CheckboxIndicator></Checkbox>
            <span>{item.title || item.id}</span>
          </label>)}
        </div>
      </fieldset>
      <Field name="checklist"><FieldLabel>Additional checklist items, one per line</FieldLabel>
        <Textarea rows={2} defaultValue={snapshot?.checklist.filter(check => check.id.startsWith('custom-')).map(check => check.label).join('\n')} />
      </Field>
    </div>
    {error && <p role="alert">{error}</p>}
    <div className="actions review-form-actions">
      <Button type="submit" data-primary disabled={busy || !availableSelection.length || !!reviewerProblem}>Pin and open review</Button>
      <DialogClose render={<Button />}>Cancel</DialogClose>
    </div>
  </form>
}

type TextAction = {
  title: string; label: string; submit: string; command: (body: string) => Operation
}

function ActionForm({ action, close, post }: {
  action: TextAction; close: () => void; post: (operation: Operation) => Promise<void>
}) {
  const [body, setBody] = useState('')
  const [busy, setBusy] = useState(false)
  async function save(event: FormEvent) {
    event.preventDefault()
    if (!body.trim()) return
    setBusy(true)
    try { await post(action.command(body)); close() } catch {}
    finally { setBusy(false) }
  }
  return <form className="review-form" onSubmit={event => void save(event)}>
    <h4>{action.title}</h4>
    <Field><FieldLabel>{action.label}</FieldLabel><Textarea required rows={3} value={body} onValueChange={setBody} /></Field>
    <div className="actions"><Button type="submit" disabled={!body.trim() || busy}>{action.submit}</Button>
      <Button type="button" onClick={close}>Cancel action</Button></div>
  </form>
}

function Digest({ value }: { value: string }) {
  const [copied, setCopied] = useState(false)
  return <span className="digest">
    <code title={value}>{value.length > 16 ? value.slice(0, 12) + '…' + value.slice(-6) : value}</code>
    <Button aria-label="Copy snapshot digest" onClick={async () => {
      try { await navigator.clipboard.writeText(value); setCopied(true); toast.success('Digest copied') }
      catch { toast.error('Could not copy the digest') }
    }}>{copied ? 'Copied' : 'Copy'}</Button>
  </span>
}

function PinnedReference({ name, reference }: { name: string; reference: Reference }) {  const [open, setOpen] = useState(false)
  return <details onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>{reference.path || reference.title || name}{reference.available === false && ' · Unavailable when pinned'}</summary>
    {open && (reference.source ? (
      reference.kind === 'mermaid' || reference.path?.endsWith('.mmd')
        ? <Diagram source={reference.source} />
        : <pre>{reference.source}</pre>
    ) : (reference.hash || reference.digest) && <p><code>{reference.hash || reference.digest}</code></p>)}
  </details>
}

function ReviewDetail({ review, actor, apply, busy }: {
  review: Review; actor: Actor; apply: (operation: Operation) => Promise<void>; busy: boolean
}) {
  const [action, setAction] = useState<TextAction>()
  const snapshot = review.snapshot
  const progress = reviewProgress(review, actor)
  const { canJudge, canApprove } = progress
  const actionButton = (title: string, label: string, submit: string, command: TextAction['command']) =>
    <Button onClick={() => setAction({ title, label, submit, command })}>{title}</Button>
  const post = (operation: Operation) => { void apply(operation).catch(() => {}) }
  const track = [
    { label: 'Pinned', state: 'done' },
    { label: 'Judging', state: progress.allJudged ? 'done' : 'current' },
    ...(review.blockers.length ? [{ label: 'Blockers', state: progress.openBlockers ? 'current' : 'done' }] : []),
    { label: 'Sign-off', state: progress.phase === 'approved' ? 'done' : progress.allJudged && !progress.openBlockers ? 'current' : 'todo' },
  ]

  return <article className="review-detail">
    <h3 className="review-title">{snapshot.title}</h3>
    <p className="review-status-line">
      <span data-state={review.status}>{review.status === 'approved' ? 'Approved' : 'In review'}</span>
      <span className="review-status-meta">{snapshot.board.title} · revision {snapshot.board.revision}</span>
    </p>
    <ol className="review-track" aria-label="Review progress">{track.map(step =>
      <li key={step.label} data-state={step.state}><i aria-hidden="true" />{step.label}</li>)}</ol>
    <p className="review-next" role="status">{progress.next}</p>
    {progress.role === 'author' && <p className="review-role">You opened this review. Assigned reviewers judge it; you cannot approve your own. You can comment{snapshot.owner === actor.id ? ' and respond to blockers' : ''}.</p>}
    {progress.role === 'owner' && <p className="review-role">As decision owner you respond to blockers. Assigned reviewers judge the checklist and sign off.</p>}
    {canJudge && <Progress className="review-progress" value={progress.total ? Math.round(progress.myPassed / progress.total * 100) : 0}>
      <ProgressLabel>Your judgments</ProgressLabel>
      <ProgressValue />
      <ProgressTrack><ProgressIndicator /></ProgressTrack>
    </Progress>}
    <dl className="review-summary">
      <dt>Objective</dt><dd>{snapshot.objective}</dd>
      {snapshot.rationale && <><dt>Rationale</dt><dd>{snapshot.rationale}</dd></>}
      <dt>Decision owner</dt><dd>{snapshot.owner}</dd>
      <dt>{snapshot.review_kind === 'results' ? 'Observed results' : 'Verification plan'}</dt><dd>{snapshot.results}</dd>
      <dt>Assigned reviewers</dt><dd>{snapshot.reviewers.join(', ')}</dd>
      <dt>Snapshot digest</dt><dd><Digest value={review.digest} /></dd>
    </dl>
    {snapshot.evidence.length > 0 && <><h4>Evidence references</h4><ul>{snapshot.evidence.map(entry => <li key={entry}>{entry}</li>)}</ul></>}
    <details>
      <summary>Pinned board items ({snapshot.board.items.length})</summary>
      {snapshot.board.items.map(item => <details className="review-pinned-item" key={item.id}>
        <summary>{item.title || item.id}</summary>
        {item.kind === 'mermaid' && item.text ? <Diagram source={item.text} /> : <p>{item.text}</p>}
        {item.ref && <p>Reference <code>{item.ref}</code></p>}
        {actionButton('Comment on ' + (item.title || item.id), 'Item comment', 'Post item comment',
          body => ({ kind: 'comment', body, item_id: item.id }))}
      </details>)}
    </details>
    {Object.keys(snapshot.board.references).length > 0 && <details>
      <summary>Pinned references ({Object.keys(snapshot.board.references).length})</summary>
      {Object.entries(snapshot.board.references).map(([name, reference]) =>
        <PinnedReference key={name} name={name} reference={reference} />)}
    </details>}
    <h4>Checklist</h4>
    <ul className="review-checklist">{snapshot.checklist.map(check => {
      const judgments = review.judgments.filter(entry => entry.check_id === check.id)
      return <li key={check.id}>
        <div className="review-check-head">
          <strong>{check.label}</strong>
          <span className="review-check-chips">{snapshot.reviewers.map(reviewer => {
            const judgment = latestJudgment(review, check.id, reviewer)
            const state = judgment ? (judgment.passed ? 'pass' : 'fail') : 'awaiting'
            const outcome = judgment ? (judgment.passed ? 'passed' : 'needs work') : 'awaiting judgment'
            return <i key={reviewer} data-state={state}>
              <span aria-hidden="true">{reviewer}</span>
              <span className="visually-hidden">{reviewer} {outcome}</span>
              <span aria-hidden="true">{judgment ? (judgment.passed ? ' ✓' : ' ✗') : ' ·'}</span>
            </i>
          })}</span>
        </div>
        {judgments.length > 0 && <ul>{judgments.map(entry => <li key={entry.actor.id}>
          {entry.actor.id} · {entry.passed ? 'Pass' : 'Needs work'}{entry.reason && ' · ' + entry.reason}
        </li>)}</ul>}
        {canJudge && <div className="actions">
          <Button disabled={busy} onClick={() => post({ kind: 'judge', check_id: check.id, passed: true })}>
            Pass {check.label}
          </Button>
          {actionButton('Needs work for ' + check.label, 'What needs work?', 'Record judgment',
            body => ({ kind: 'judge', check_id: check.id, passed: false, reason: body }))}
          {actionButton('Block ' + check.label, 'Blocking concern', 'Record blocker',
            body => ({ kind: 'block', check_id: check.id, body }))}
        </div>}
      </li>
    })}</ul>
    {review.blockers.length > 0 && <><h4>Blockers</h4>
      <ul>{review.blockers.map(blocker => <li key={blocker.id}>
        <p>{blocker.resolution ? 'Resolved' : 'Open'} · {blocker.actor.id} · {blocker.body}</p>
        {blocker.response && <p>Owner response · {blocker.response.body}</p>}
        {blocker.resolution && <p>Verified by {blocker.resolution.actor.id} · {blocker.resolution.body}</p>}
        {!blocker.response && actor.id === snapshot.owner
          && actionButton('Respond to blocker ' + blocker.check_id, 'Owner response', 'Record owner response',
            body => ({ kind: 'respond', blocker_id: blocker.id, body }))}
        {canJudge && blocker.response && !blocker.resolution && blocker.response.actor.id !== actor.id
          && actionButton('Verify blocker resolution ' + blocker.check_id, 'Verification summary', 'Resolve blocker',
            body => ({ kind: 'resolve', blocker_id: blocker.id, body }))}
      </li>)}</ul>
    </>}
    <h4>Review discussion</h4>
    {review.comments.length > 0 && <ul>{review.comments.map(comment => <li key={comment.id}>
      <strong>{comment.actor.id}</strong>
      {comment.item_id && ' on ' + (snapshot.board.items.find(item => item.id === comment.item_id)?.title || comment.item_id)}
      <p>{comment.body}</p>
    </li>)}</ul>}
    {actionButton('Add review comment', 'Review comment', 'Post review comment', body => ({ kind: 'comment', body }))}
    {action && <ActionForm key={action.title} action={action} close={() => setAction(undefined)} post={apply} />}
    <h4>Sign-off</h4>
    {review.approvals.length > 0 && <ul>{review.approvals.map(approval =>
      <li key={approval.actor.id}>{approval.actor.id} · {approval.actor.verified ? 'Verified account' : 'Self-attested local identity'}</li>,
    )}</ul>}
    {canJudge && <Button disabled={!canApprove || busy} data-agent-confirm="Sign off on the pinned design review"
      onClick={async () => {
        const yes = await confirm({
          title: 'Approve this pinned review?',
          description: `You are signing off on snapshot ${review.digest}. Approval records your judgment of the pinned checklist; later board changes need a new revision.`,
          confirmLabel: 'Approve', cancelLabel: 'Cancel',
        })
        if (yes) post({ kind: 'approve', digest: review.digest })
      }}>Approve pinned review</Button>}
    <details>
      <summary>Review activity ({review.events.length})</summary>
      <ul>{review.events.map(event => <li key={event.op_id}>
        {event.actor.id} · {event.kind} · <time dateTime={event.at}>{event.at}</time>
      </li>)}</ul>
    </details>
    <div className="actions">
      <a download={'design-review-' + review.id + '.md'} href={'/api/reviews/' + review.id + '/export?format=markdown'}>Download Markdown</a>
      <a download={'design-review-' + review.id + '.json'} href={'/api/reviews/' + review.id + '/export?format=json'}>Download JSON</a>
    </div>
  </article>
}

export function DesignReviews(props: Props) {
  return <ReviewPanel key={props.boardId + ':' + (props.initialReviewId ?? '')} {...props} />
}

function ReviewPanel({ boardId, token, actor, initialReviewId, active = true }: Props) {
  const [reviews, setReviews] = useState<Summary[]>([])
  const [reviewId, setReviewId] = useState(initialReviewId)
  const [review, setReview] = useState<Review>()
  const [board, setBoard] = useState<Board>()
  const [creating, setCreating] = useState(false)
  const [previous, setPrevious] = useState<Review>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const send = useReviewCommand(token)
  const visibleReview = review?.id === reviewId ? review : undefined
  const canEdit = actor.role === 'editor' || actor.role === 'admin'
  const listPath = '/api/boards/' + boardId + '/reviews'

  useEffect(() => {
    if (!active) return
    let activeEffect = true
    const update = () => request<{ reviews: Summary[] }>(listPath, token)
      .then(result => { if (activeEffect) setReviews(result.reviews) })
      .catch(error => { if (activeEffect) setError(errorMessage(error)) })
    void update()
    const timer = window.setInterval(update, 3000)
    return () => { activeEffect = false; window.clearInterval(timer) }
  }, [listPath, token, active])

  useEffect(() => {
    if (!reviewId || !active) return
    let activeEffect = true
    const update = () => request<Review>('/api/reviews/' + reviewId, token)
      .then(result => {
        if (activeEffect) setReview(current => current?.id === result.id && current.revision >= result.revision ? current : result)
      })
      .catch(error => { if (activeEffect) setError(errorMessage(error)) })
    void update()
    const timer = window.setInterval(update, 3000)
    return () => { activeEffect = false; window.clearInterval(timer) }
  }, [reviewId, token, active])

  function loadBoard() {
    setError('')
    request<Board>('/api/boards/' + boardId, token).then(setBoard).catch(error => setError(errorMessage(error)))
  }

  async function apply(operation: Operation) {
    if (!reviewId) return
    setBusy(true)
    setError('')
    try { setReview(await send<Review>('/api/reviews/' + reviewId + '/ops', operation)) }
    catch (error) { setError(errorMessage(error)); throw error }
    finally { setBusy(false) }
  }

  return <section className="design-reviews" aria-label="Design reviews">
    {canEdit && <Dialog open={creating} onOpenChange={open => {
      setCreating(open)
      if (open) loadBoard()
      else setPrevious(undefined)
    }}>
      <DialogTrigger render={<Button className="review-new" />}>New design review</DialogTrigger>
      <DialogContent className="dialog design-review-dialog">
        <div className="review-dialog-head">
          <DialogTitle>{previous ? 'Open review revision' : 'Open design review'}</DialogTitle>
          {error && !board && <Button onClick={loadBoard}>Refresh board items</Button>}
        </div>
        {error && !board && <p role="alert">{error}</p>}
        {board ? <ReviewEditor board={board} actor={actor} existing={previous} submit={async payload => {
          const next = await send<Review>(listPath, payload)
          setReview(next)
          setReviewId(next.id)
          setReviews(result => [{
            id: next.id, title: next.snapshot.title, status: next.status,
            board_revision: next.snapshot.board.revision,
          }, ...result.filter(entry => entry.id !== next.id)])
          setCreating(false)
          setPrevious(undefined)
        }} /> : <p className="review-loading">Loading board items…</p>}
      </DialogContent>
    </Dialog>}
    {error && <p role="alert">{error}</p>}
    <ul className="review-list">{reviews.map(entry => <li key={entry.id}>
      <Button aria-pressed={entry.id === reviewId} onClick={() => { setReviewId(entry.id); setError('') }}>
        {entry.title} · {entry.status === 'approved' ? 'Approved' : 'Open'}
      </Button>
    </li>)}</ul>
    {!reviews.length && !reviewId && <p>No reviews for this board.</p>}
    {visibleReview && <ReviewDetail key={visibleReview.id} review={visibleReview} actor={actor} apply={apply} busy={busy} />}
    {canEdit && visibleReview?.snapshot.board.id === boardId && <Button className="review-propose" onClick={() => {
      setPrevious(visibleReview)
      setCreating(true)
      loadBoard()
    }}>Propose new revision</Button>}
  </section>
}
