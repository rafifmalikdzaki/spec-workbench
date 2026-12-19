---
name: board-history
description: Bounded exhaustive check of collaborative board history polling, bounded tails, receipt replay, and rejected-write rollback in BoardStore. Use when changing board change history, `BoardStore.history`/`changes`, `/api/boards/<id>/changes`, tail or limit queries, operation receipts, or callers that poll board changes.
---

# Board history

Verify the promises that make board polling safe for multiple clients:

1. **Contiguous incremental pages.** `BoardStore.history(board_id, since)` returns
   every committed change with revision greater than `since` in ascending
   revision order, with no gap or duplicate.
2. **Bounded tail.** `history(board_id, tail=K)` returns the latest
   `min(K, revision)` changes in ascending order, reports the current revision,
   and sets `has_more` exactly when older changes exist.
3. **Rejected writes leave no trace.** A failed `BoardStore.apply` leaves the
   board revision, history, and receipts unchanged.
4. **Idempotent retry.** Replaying an accepted operation returns the same
   revision and history without appending a second change.

A break in any of these makes a collaborators' activity feed or offline
catch-up skip or repeat edits. The board state-machine model in
`skills/verify-boards` covers operation semantics; this check covers the
read model and receipt history around SQLite transactions.

## Does my change touch the checked code?

Covered files and functions:

- `src/spec_workbench/boards.py`: `BoardStore.history`, `BoardStore.changes`,
  `BoardStore.apply`, `BoardStore.apply_batch`, `_apply_locked`, and the
  `board_changes`/`board_states` SQL used by them.
- Callers: `src/spec_workbench/board_workspace.py` (`changes` and `history`
  branches, `layout_board`, `populate_pipeline`) and `web/src/workspace.ts`
  polling, plus TUI/CLI consumers of `changes`.

Run this check when a diff touches those paths or any schema/migration that
changes `board_states` or `board_changes`.

## Run the check

One command:

```sh
uv run python skills/board-history/verify_history.py
```

It prints a PASS count or a failure naming the exact command sequence and
property. The check is a bounded exhaustive generator over the real
`BoardStore` and a temporary SQLite database; it uses no mock store.

## If it fails

Read the failed property and the sequence in the output. Reproduce the same
sequence with a small Python snippet using `BoardStore`, then inspect the query
or transaction order in `boards.py`. A real violation is a bug in the code, not
a reason to weaken the property. Do not change the bound or the expected
result unless the intended history contract changes; if it does, update this
skill, the script, and the product tests in the same change.

## Proven to fail

On 2026-12-19, setting the tail branch `has_more = False` in `boards.py`
produced:

```text
FAIL: P2 tail=1 has_more failed for sequence=('add', 'add') step=1: actual=False expected=True
```

Reverting the scratch line made the check return the PASS line. No product
code change was retained by this validation.

## Scope and bounds

Verified: 85 command sequences of length 0 through 3 drawn from
`add`, `edit`, `comment`, and `rename`, against one real SQLite `BoardStore`;
all `since` values for each prefix; tails of 1, 2, 3, 5, and 160; accepted
receipt replay; rejected operations from duplicate IDs, missing items, and
stale expectations. The run is deterministic and takes under two seconds.

Not verified: concurrent readers/writers across processes, crash durability of
SQLite, dist/exchange semantics beyond the listed commands, UI rendering, or
more than three commands in one sequence. The existing
`skills/verify-boards` TLA+ model covers board operation semantics up to four
sequential operations and concurrent committed writes.

## Keep verification in step

Coverage record:

- Covered: `BoardStore.history`, `BoardStore.changes`, `BoardStore.apply`,
  `BoardStore.apply_batch`, `_apply_locked`, and the history/transaction SQL.
- Sync commit: `31055e20f2c49485154385f3e50b06aea87657c9` (code state before this
  verification skill was added).
- Last confirmed passing: 2026-12-19.

When covered code changes, run the check. If the contract changed
intentionally, update the script, expected bounds, and this record in the same
commit. Move the sync commit forward only after the check passes and the new
commit describes the checked code.
