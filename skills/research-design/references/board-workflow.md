# Board design review

## Gather current context

Run `uv run spec board list` and identify the study board. In a containerized
checkout, use `./workbench spec board list` and the same CLI arguments. For a shared
workspace, supply its origin with `--server` before the command. Use
`spec board context BOARD_ID --item ITEM_ID` for each affected set of
items. Capture the board revision, item IDs, linked source hashes, and the
research decision this changes. Read full discussion only when the task
requires it.

## Update the board

Use `spec board add` for a new note or diagram, `spec board populate-dag BOARD_ID`
to materialize `design.yaml` processes and `depends_on` wires onto a study board,
`spec board layout BOARD_ID` to auto-arrange cards topologically, or
`spec board edit BOARD_ID ITEM_ID` to update item fields with automatic per-field
version checks. For raw operations, use `spec board apply BOARD_ID FILE`, passing
the current field versions from `spec board show`. Give each operation an ID and
retry an identical operation using its existing ID. If the version is stale,
preserve the user's edit, read the new value, and surface the choices.

## Open and hand off the review

Open a review for the selected items with `spec review open BOARD_ID FILE`.
The file is JSON with `title`, `objective`, `rationale`, `owner`, `results`,
`review_kind` (`design` or `results`), `reviewers`, and `item_ids`. Add
`evidence` for results, `expected_revision` for the board revision you
inspected, and an `op_id` for retries. Name real reviewers other than the
author and decision owner. Read the result back and report its snapshot digest. See
`docs/boards.md` in the Spec Workbench checkout for additional commands.

Reviewers judge the pinned checklist and sign using their own identity.
Report pending approvals and unresolved blockers precisely. For a GitHub PR
use `spec review export REVIEW_ID --format markdown` and the JSON counterpart.
Use `spec status` and `spec diff` separately for the Git implementation
change. A new board change requires a new pinned revision for sign-off.
