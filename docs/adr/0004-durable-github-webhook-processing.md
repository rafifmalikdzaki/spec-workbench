# ADR 0004: Durable GitHub webhook processing

- Status: Proposed
- Date: 2026-12-15
- Owners: spec-workbench maintainers

## Context

`spec-github` verifies the `X-Hub-Signature-256` signature and puts accepted
events into an in-memory `Queue(maxsize=256)` (`src/spec_workbench/github_app.py:188-259`).
The webhook replies 202 after enqueue. A daemon thread evaluates events and
publishes the `research-design` check run.

This is acceptable for the documented single-instance pilot. It loses accepted
events on restart, does not survive queue saturation beyond a 503, and logs only
the exception type when evaluation fails (`github_app.py:207-211`). It cannot
support multiple replicas or auditable replay.

## Decision

Keep the single-instance pilot boundary for this remediation, and do not add
new queue infrastructure yet. Before enabling this service for team-wide
enforcement or more than one replica, replace the in-memory queue with a
durable SQLite outbox in a dedicated database file owned by `spec-github`.

The future outbox contract:

- Persist the verified event payload, repository, delivery ID, and receipt time
  before acknowledging 202.
- Deliver at least once. Evaluation must be idempotent because the same event
  can be redelivered after a crash or retry.
- Deduplicate by GitHub delivery ID where present and by
  `(repository, event, action, head SHA, pull request number)` for derived work.
- Record attempts, status, last error, and completion time. Retry transient
  GitHub failures with bounded exponential backoff; do not retry invalid
  payloads forever.
- Expose a replay command or administrative operation that resets a failed item
  to pending and emits a structured log line.
- Keep check-run publication idempotent by reusing the `external_id`
  `pr-<number>:<head>` rule already implemented in `publish`.

## Options considered

1. **In-memory queue (current).** Lowest complexity, acceptable for a
   single-instance pilot, unacceptable for durable team enforcement.
2. **SQLite outbox in a dedicated file.** No new service dependency, survives
   restart on one host, simple backup, sufficient for a small team. Recommended
   for the next step.
3. **External queue.** Better for multiple hosts and high volume, but adds a
   broker, credentials, and deployment surface the pilot does not need.
4. **Synchronous evaluation.** Simplest failure reporting but makes GitHub wait
   on git fetch and check evaluation, and still loses work if the request
   times out. Reject.

## Migration constraints

- The queue database must be separate from the shared board database so board
  backups and GitHub delivery state have independent lifecycles.
- Startup must recover pending and leased items. A worker lease needs an expiry
  so a crashed process does not hold an item forever.
- Webhook acknowledgement must occur only after durable insert. Preserve the
  current HMAC verification and repository allowlist checks before insert.
- Keep the existing check-run `external_id` semantics and test that a duplicate
  delivery does not create a second check run.

## Open questions

- What retention window is needed for delivered and failed events?
- Should replay be a CLI command on the service host or a small authenticated
  admin endpoint?
- How should the service report queue lag and repeated failures in production:
  structured logs only, or a metrics endpoint?
