---
name: verify-boards
description: Check a change to the collaborative board store against its verified state-machine properties. Use whenever a change touches src/spec_workbench/boards.py or tests/test_board_state_machine.py, before opening a PR that changes board operations, field-level CAS, retired IDs, links, threads, or operation receipts.
---

# Verify boards

The collaborative board store in `src/spec_workbench/boards.py` serializes
concurrent mutations through SQLite `BEGIN IMMEDIATE` and upholds seven
promises across all nine board operations:

1. **No dangling links.** Every live link connects two live items (`_link_add`
   checks endpoints, and `_item_remove` retires incident links).
2. **Retired IDs stay retired.** Deleted item and link IDs are recorded in
   `_retired_items` and `_retired_links` and can never be reused by new
   entities or resurrected by replaying an old creation receipt (`_reserve`).
3. **Threads stay anchored.** Every thread points to an existing or retired
   item ID, keeps its opening comment ID equal to the thread ID, and stays
   readable after the item is removed (`_thread_add`, `_import_thread`).
4. **Field-level CAS prevents silent lost updates.** Concurrent edits to
   different fields compose cleanly, while an `item_edit` with a stale
   expected field version raises `BoardConflict` and rolls back the whole
   patch on any error (`_item_edit`).
5. **Board-level CAS guards destructive or board-wide writes.** `item_remove`
   and `board_rename` require `expected_revision` to equal the current board
   revision (`_board_cas`).
6. **Role and verification guards hold.** Only `editor` and `admin` actors can
   add, edit, remove, or rename board entities; a `member` can only resolve a
   thread they authored with the same `(id, verified)` pair (`_same_actor`).
7. **Receipts are idempotent and failures leave no trace.** Replaying an
   accepted `op_id` with the same canonical operation and actor `(id,
   verified)` is a no-op; reusing an `op_id` with different content or actor
   fails with `BoardConflict`; rejected operations never record receipts; at most
   one board has kind `"master"`.

Breaking any of these harms users by corrupting shared canvases, losing
concurrent edits, leaking edit privileges to members, resurrecting deleted
cards during client retries, or splitting the master board.

## Does my change touch the verified code?

The check covers these files and functions:

- `src/spec_workbench/boards.py`: `BoardStore.apply`, `BoardStore._insert`,
  `BoardStore.import_board`, `_reserve`, `_board_cas`, `_same_actor`,
  `_item_add`, `_item_edit`, `_item_remove`, `_link_add`, `_link_remove`,
  `_thread_add`, `_thread_reply`, `_thread_resolve`, `_board_rename`.
- `tests/test_board_state_machine.py`: the always-on invariant and concurrency
  suite.
- `skills/verify-boards/model/BoardLifecycle.tla` +
  `skills/verify-boards/model/BoardLifecycle.cfg`: the TLA+ model of the same
  machine.

Run the check below whenever your diff touches any of those files, or when you
change callers that build or validate board operations
(`src/spec_workbench/board_workspace.py`, `src/spec_workbench/board_cli.py`,
`src/spec_workbench/server.py`, `web/src/workspace.ts`).

## Run the check

Run the always-on pytest suite against the real `BoardStore`:

```sh
uv run pytest tests/test_board_state_machine.py -q
```

This runs four suites against real SQLite transactions: a role/CAS/retirement
guard matrix, operation receipt replay and collision tests, a seeded generator
of 400 random operation orders checking all invariants after every step, and a
multi-threaded writer contention test across two `BoardStore` instances.

For exhaustive operation-order exploration, model-check
`skills/verify-boards/model/BoardLifecycle.tla` together with
`skills/verify-boards/model/BoardLifecycle.cfg` using the pstack `/statechart`
skill and read every result with `/statechart`. The model checks all seven
state-machine invariants (`InvLinksLive`, `InvRetiredDisjoint`,
`InvThreadsAnchored`, `InvFieldCAS`, `InvBoardCAS`, `InvRoles`,
`InvRevisionReceipts`) and `NoDeadlock` over every reachable sequence up to
four operations (two items, one link, one thread, two comments, two fields,
four actors including verified and unverified members). Refer to `/statechart`
only by name; do not hardcode its internal commands, flags, or tool paths here.

## Real bug or modeling error?

If `/statechart` reports a violation on a new counterexample trace, replay that
exact step sequence against `BoardStore` as a test in
`tests/test_board_state_machine.py`. If `BoardStore` rejects the bad step or
preserves the invariant, the model drifted from the code: fix
`BoardLifecycle.tla` until the trace matches, then update the sync commit. If
`BoardStore` reproduces the violation, or if `pytest` fails directly, report
the bug in the code's words (board revision, operation kinds, actors, and IDs)
using that counterexample.

A check that has never failed proves nothing. This verification was proven to
catch real breaks before handoff:

- Temporarily dropping the `_retired_*` lookup in `_reserve` broke
  `InvRetiredDisjoint` in `BoardLifecycle.tla` via `/statechart` (3-step
  counterexample: `ItemAdd` -> `ItemRemove` -> `ItemAdd`) and failed
  `test_guard_matrix_over_board_operations` and
  `test_generated_operation_sequences_preserve_invariants`.
- Temporarily skipping the field version equality check in `_item_edit` failed
  `test_guard_matrix_over_board_operations`,
  `test_generated_operation_sequences_preserve_invariants`, and
  `test_concurrent_field_cas_and_retry_threads_preserve_invariants`.

Reverting each scratch break restored all passes.

## Keep the verification in step with the code

Coverage record and sync commit:

- Covered: the files and functions listed above.
- Sync commit: cd39e67168479e8bf92fe4f9dd38246d4b193791

When `src/spec_workbench/boards.py` or any of its models or invariant tests
changes after the sync commit, check whether the promises still hold. Move the
sync commit forward only after you run `uv run pytest tests/test_board_state_machine.py -q`,
model-check `BoardLifecycle.tla` via `/statechart`, and update
`BoardLifecycle.tla` plus `tests/test_board_state_machine.py` if an operation
guard, field rule, or state field intentionally changed. When an intended change
breaks an existing invariant, update the invariant and model in the same commit
and explain why in the commit message.

## Scope and bounds

Verified: single-board state transitions across all 9 operation kinds up to 4
operations exhaustively in TLC (`3,395` distinct states), plus 400 seeded
operation orders, guard/receipt collision matrices, `import_board` sanitization,
master-singleton enforcement, and 4-writer `ThreadPoolExecutor` contention
against real SQLite `BoardStore`. Writer concurrency in production is
serialized by SQLite `BEGIN IMMEDIATE` inside `BoardStore._insert` and
`BoardStore.apply`, matching the model's one-step-at-a-time semantics.

Not covered: design reviews (`src/spec_workbench/board_reviews.py` and
`board_review_state.py`, covered separately by `skills/verify-board-reviews`),
HTTP/session authentication (`src/spec_workbench/server.py`,
`src/spec_workbench/board_auth.py`), frontend/TUI state management, cross-board
pinned references (`board_workspace.py`), and model sequences longer than four
operations. A pass covers the model and stated bounds, not the entire system.
