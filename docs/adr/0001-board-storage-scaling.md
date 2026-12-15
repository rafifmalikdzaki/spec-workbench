# ADR 0001: Board storage scaling

- Status: Proposed
- Date: 2026-12-15
- Owners: spec-workbench maintainers

## Context

`BoardStore` keeps one JSON document per board in `board_states` and appends one
row per accepted operation in `board_changes` (`src/spec_workbench/boards.py`).
Every read loads and parses the whole document. Every write loads it, mutates
it in memory, and writes it back inside `BEGIN IMMEDIATE`.

The current design makes per-field CAS, retired IDs, and operation receipts
straightforward. The cost grows with the whole board rather than the changed
item. A deterministic local benchmark on 20 repeats measured:

| Items | JSON bytes | Read p95 | Single edit p95 | Overview p95 |
| --- | --- | --- | --- | --- |
| 10 | 2,671 | 0.21 ms | 0.46 ms | 0.84 ms |
| 100 | 26,517 | 0.65 ms | 1.67 ms | 0.90 ms |
| 500 | 136,677 | 1.55 ms | 4.71 ms | 1.15 ms |

The benchmark is reproducible with `uv run python
scripts/benchmark_board_store.py`. These numbers are local measurements, not
production SLO measurements.

## Decision

Keep the JSON snapshot for now. Do not migrate the production schema in this
remediation. Revisit when a measured workload crosses one of these triggers:

- a board exceeds 2,000 live items or 500 KB of serialized state;
- read, edit, or overview p95 exceeds 25 ms in production-like use;
- sustained write contention causes user-visible conflicts or timeouts.

## Options considered

1. **Current JSON snapshot plus change log.** Smallest diff, preserves current
   CAS and export semantics, and meets the measured range. Keep it.
2. **Normalized SQLite tables.** Store items, links, threads, comments, and
   field versions in indexed tables. This reduces write amplification, but
   requires transactional rewrite of export, history, conflicts, rollback, and
   the board state-machine model.
3. **Snapshot plus replayable event log with compaction.** Keep event delivery
   and add periodic snapshot checkpoints. Useful if history-based recovery or
   audit replay becomes a requirement, not merely for speed at these sizes.

## Migration constraints

- `tests/test_board_state_machine.py` and
  `skills/verify-boards/model/BoardLifecycle.tla` encode the current revision,
  receipt, retired-ID, and field-version rules. Any storage change must preserve
  or explicitly update those guarantees in the same unit.
- `spec board export` and `spec board import` are public contracts. A migration
  needs a versioned export schema, an importer, and a test that imports an
  existing schema-1 board without changing visible fields.
- Operation IDs, actor verification, and `(actor)`-based receipt matching must
  remain idempotent under concurrent retries.
- Do not use long-lived dual writes. Build an offline migration that reads the
  old database, writes a new one, verifies counts and digests, and allows a
  rollback by retaining the old file.

## Open questions

- What is the realistic worst-case board size for a team study, and how many
  concurrent editors does it have?
- Should board history become replayable state, or remain an audit log?
- Does normalized storage need a TLA+ model rewrite, or can the existing model
  keep an abstraction boundary at the operation layer?
