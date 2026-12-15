# ADR 0003: Board-to-repository promotion

- Status: Proposed
- Date: 2026-12-15
- Owners: spec-workbench maintainers

## Context

The product separates canonical repository records from board sketches. A board
card can propose a new process, but the board cannot promote it into a
repository file. `docs/design/library-pipeline-board.md:149-153` names that
promotion path as out of scope, leaving custom process ideas stranded on a
board.

The board remains the place for freeform exploration. The repository remains
the single source of truth for design records that affect impact, lock hashes,
review owners, and checkpoints.

## Decision

Define promotion as an explicit, reviewable operation that creates a draft
repository change and opens a pull request. It must never write directly to
`main`, and the board must never become the canonical process store.

The first supported operation is `spec board promote BOARD_ID ITEM_ID` (name is
a proposal, not yet implemented). It reads one board card and emits:

1. A proposed `design.yaml` entry with process ID, owner, backup, decision IDs,
   acceptance checks, code globs, required evidence, and dependencies.
2. A new Markdown process record under `docs/design/` with decision headings
   that satisfy `spec snapshot(strict=True)`.
3. A validation report naming every referenced path, owner, backup, and
   dependency and any unresolved requirement.
4. A branch and pull request created only after an explicit preview confirmation.

Promotion is blocked for schema-1 repositories unless the card maps cleanly to
one of the seven required processes. Broader promotion waits for the schema-v2
decision in ADR 0002.

## Validation rules

- The promoter must be an editor or admin in the board workspace.
- The card must have a title, a requested process ID, an owner, a distinct
  backup, at least one decision ID, and at least one acceptance check.
- Code globs and evidence paths must pass `verify_path` and match existing or
  planned files. The promotion preview reports missing targets instead of
  creating empty placeholders.
- The board card remains unchanged. After the pull request merges, a later
  explicit operation may link the card to `artifact:<process-id>`.
- Promotion must be idempotent by board item ID and draft digest. Retrying the
  same operation must return the existing draft or pull request, not create a
  second one.
- The PR body must include the affected process, decision IDs, validation
  results, and the fact that a board sketch is not a review approval.

## Migration constraints

- Schema 1 has a fixed process set. Promotion must either reject an unmapped ID
  or require the caller to choose one of the existing seven IDs.
- The proposal must include lock and disposition updates only in the same
  commit as the manifest/source change, so `spec verify` cannot pass on a
  partial promotion.
- Existing board exports and review snapshots must continue to work without a
  new reference kind.

## Open questions

- Should promotion create a local working-tree draft that a human commits, or
  always open a PR through the GitHub App?
- Who owns the promoted process when the board card has no repository owner
  metadata: the promoter, a declared board owner, or a mandatory prompt?
- Should a board card be allowed to reference an existing repository process
  for a promotion proposal that updates that process instead of adding one?
