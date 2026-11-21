---
name: verify-board-reviews
description: Check a change to the design-review lifecycle against its verified state-machine properties. Use whenever a change touches src/spec_workbench/board_reviews.py or tests/test_review_state_machine.py, before opening a PR that changes review sign-off, blockers, or operation receipts.
---

# Verify board reviews

The design-review lifecycle in `src/spec_workbench/board_reviews.py` is an
implicit state machine: a review is `open`, moves to `approved` through one
successful `approve`, and blockers move `open -> responded -> resolved`.
The promise: an approval is only recorded when the approver is an assigned
reviewer other than the author, that reviewer passed every pinned checklist
item, every opened blocker was resolved by a different reviewer after an
owner response, and the pinned digest matches. Breaking this harms users by
letting an unvetted design reach sign-off. Once `approved`, only `comment` and
further `approve` operations may change the review.

## Does my change touch the verified code?

The check covers these files and functions:

- `src/spec_workbench/board_reviews.py`: `_apply`, `_comment`, `_judge`,
  `_block`, `_respond`, `_resolve`, `_approve`, `_checklist_passes`,
  `ReviewStore.create_review`, `ReviewStore.apply` (operation receipts).
- `tests/test_review_state_machine.py`: the always-on invariant suite.
- `skills/verify-board-reviews/model/ReviewLifecycle.tla` +
  `ReviewLifecycle.cfg`: the TLA+ model of the same machine.

If your diff touches any of them, run the check below. If it does not, you
still must run it when you change callers of these functions
(`src/spec_workbench/board_cli.py`, `src/spec_workbench/server.py`,
`web/src/DesignReviews.tsx`), because they can feed the machine new operation
shapes.

## Run the check

One command, also run by CI on every PR:

```sh
uv run pytest tests/test_review_state_machine.py -q
```

The suite replays a seeded generator of 300 operation orders plus a scripted
guard matrix against the real `ReviewStore`, asserting the invariants above
after every step, and proves receipts idempotent: replaying the same
`op_id` with the same content is a no-op, the same `op_id` with different
content is rejected, and a rejected operation leaves no receipt behind.

For deeper order exploration, model-check
`skills/verify-board-reviews/model/ReviewLifecycle.tla` with the pstack
`/statechart` skill and read every result with that skill. The model checks
six invariants over every order of up to four operations (one review, one
checklist item, two blockers, four operation ids, four actors). Do not copy
its commands or paths here; they change between releases.

## Real bug or modeling error?

If the TLA+ check reports a violation, replay the counterexample path against
the real code, one step per action, as a new test in
`tests/test_review_state_machine.py`. If the real code does not reproduce the
violation, the model is wrong, not the code: fix the model until the path
replays, then report what the code actually does. If the pytest suite fails,
the bug is in the code: report the failing order in the code's terms
(operation kinds, actors, blocker ids) with the counterexample.

A check that has never been seen failing proves nothing. This suite was
proven to fail by temporarily removing the blocker-resolution guard from
`_approve`: `test_guard_matrix_over_operation_orders` and
`tests/test_board_reviews.py` both fail with that scratch change and pass
after reverting it.

## Keep the verification in step with the code

Coverage record and sync commit:

- Covered: the files and functions listed above.
- Sync commit: 2d3718623d20500c0403dd9a745f02e838412e96

When the covered code changes after the sync commit, this verification needs
another look. Move the sync commit forward only after you have confirmed that
both the pytest suite and the TLA+ model still describe the code at the new
commit: run the suite, rerun the model with `/statechart`, and update
`skills/verify-board-reviews/model/ReviewLifecycle.tla` when a guard, state
field, or handler changed. If a change is intended and breaks an invariant,
update the invariant and the model in the same commit and say why in the
commit message.

## Scope and bounds

Verified: the single-review lifecycle above, every operation order up to four
operations in the model, and 300 seeded orders plus the guard matrix against
the real store. Writer concurrency is serialized by SQLite `BEGIN IMMEDIATE`
in `ReviewStore._write`, so the model's one-step-at-a-time semantics match
the real store.

Not covered: multi-review predecessor chains, the board store
(`src/spec_workbench/boards.py`), HTTP session and proxy auth
(`src/spec_workbench/server.py`, `src/spec_workbench/board_auth.py`), the web
UI, and orders longer than four operations in the model. A pass covers the
model and the bound, not the whole system.
