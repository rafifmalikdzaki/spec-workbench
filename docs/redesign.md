# Redesign coordination contract

This page is the shared contract for the parallel redesign lanes. ADR 0005
records the storage decision and ADR 0006 records the canvas and shell
decision. This page records who builds what, the interfaces other lanes code
against, the order those lanes integrate in, and the failure modes review
checks first. Schema 1 stays in this release. A lane may not change the
process schema, the migration rules in ADR 0005, or the interaction contract
in ADR 0006 without an ADR update.

## Lane map

One line per lane. Status comes from the commit that proves the work, never
from prose in a branch description or a pull request body. A lane with no
proving commit is pending, whatever its branch claims.

| Lane | Branch | Owning files | Status source |
| --- | --- | --- | --- |
| Identifiers | `feat/native-upgrade` | `src/spec_workbench/identifiers.py`, its tests, and the legacy validator wiring in `boards.py`, `board_review_validation.py`, and `board_workspace.py` | `db8e12c` adds the module and tests. `eb81622` routes the legacy validators through it. |
| Storage kernel | `feat/plan1-kernel` | `src/spec_workbench/storage/` package, `src/spec_workbench/migration.py`, and their tests. Owns the object interface below. | `111bade` object store, `d1e69b7` catalog, `524bff7` scene snapshots, `4336427` offline migration. Merged as `ed1ccd3`. `spec store migrate` CLI wiring and garbage collection remain with the service slice. |
| Persistent sessions | `feat/persistent-sessions` | `src/spec_workbench/board_auth.py`, the session-secret wiring in `src/spec_workbench/server.py`, and `tests/test_persistent_sessions.py`. Browser draft recovery is a later slice, not this lane. | `6b51776` persists the secret in the workspace database. `259651c` adds restart-survival tests. Merged as `468e0f5`. |
| Canvas engine | `feat/canvas-engine` | New files only under `web/src/canvas/`: typed scene model, pure reducer, and their tests. `web/src/boardEngine.ts` stays untouched until the renderer slice. | `60a4292` adds the scene model. `de51cb6` adds the reducer. `0125883` adds tests. Merged as `6c32d50`. |
| Docs | `feat/redesign-adrs` | `docs/adr/0005-hybrid-catalog-object-store.md`, `docs/adr/0006-canvas-engine-and-shell.md`, and this file. No other files. | The commits on `feat/redesign-adrs` that add those three files. |

## Interface contracts

Other lanes code against these contracts. A contract changes only by
amending the ADR that owns it, in the same change that updates its callers.

**Object store.** Four operations move bytes. `put` stores bytes and returns
their SHA-256 digest. `get` returns the bytes for a digest, and missing or
corrupt content is an error, never empty bytes. `exists` reports whether a
digest is present. `put_if_absent` stores bytes only if the digest is not
already present and returns the digest either way. Stored objects are
immutable. Equal bytes always produce equal digests, so `put` and
`put_if_absent` are idempotent under retry.

**Scene content.** A scene is an immutable manifest object plus immutable
part objects it references by digest. Editing a scene writes new parts and a
new manifest. No writer edits a stored manifest or part in place.

**Catalog.** The catalog owns refs and receipts, and nothing else moves a
ref. A ref move is a compare-and-swap against the expected previous digest.
Receipts key on stable operation IDs, so retries replay safely. Objects are
written before the catalog commit that moves a ref, per ADR 0005. Auth
sessions and sync cursors also live in the catalog.

**CLI verbs.** Top-level verbs are `status`, `snapshot`, `log`, `diff`,
`branch`, `switch`, `merge`, `restore`, and `sync`. Domain namespaces sit
under the verbs, for example a board-scoped status or a review-scoped
snapshot. New surfaces use the verb-first shape. Legacy commands such as
`spec board ...` and `spec review ...`, and legacy HTTP routes, remain as
adapters for one release. An adapter delegates to the same catalog and
object code paths as its verb-first replacement. It may not write around
the write-order rule, receipt checks, or artifact validation, and it is
removed in the release after this one.

**Canvas and shell.** The canvas engine consumes the typed scene graph from
ADR 0006 and emits operations with stable IDs. The shell consumes those
operations and presents conflicts as choices. Neither layer talks to the
object store directly. Both go through the service and catalog.

## Integration order

Lanes integrate in this order, and each step lands on a green check before
the next step starts.

1. **Identifiers.** Stable IDs and digests first, because operations,
   receipts, objects, and connectors all bind to them.
2. **Storage.** Catalog, object store, write order, and the offline
   migration with verification. Nothing persists new content before this
   lands.
3. **Sessions.** Auth sessions in the catalog and recoverable work sessions
   and drafts, once the catalog exists to hold them.
4. **Service.** The API surface over catalog and objects, including legacy
   route adapters.
5. **CLI.** Verb-first commands and legacy command adapters over the
   service.
6. **Canvas.** The scene engine against the service, producing operations
   the catalog already knows how to receive.
7. **Shell.** Canvas-first shell, command search, conflict choice UI, and
   the semantic accessibility tree.
8. **S3 backend and hardening.** The S3-compatible backend behind the object
   interface proven on the filesystem backend, then garbage collection
   racing tests, backup and restore, and migration hardening.

## Review focus

Review checks these failure modes before it checks anything else. Each one
needs a run that would fail if the mode regressed. A prose claim in a pull
request body is not evidence for any of them.

- **Half-finished migration.** The source database is byte-identical after
  migration, verification covers IDs, revisions, retired IDs, receipts, and
  review digests, and no switch happens on a partial pass. There are no dual
  writes between the old and new stores at any point.
- **Concurrent retries and sync.** The same operation ID submitted twice has
  one effect. A compare-and-swap loser gets an explicit conflict, never a
  silent overwrite. Three-way field merges run against the common ancestor,
  and a conflict the merge cannot settle stays visible.
- **Dangling connectors after remove or merge.** Deleting a node, and merging
  a branch in which its endpoint was removed or retired, must not leave a
  connector bound to a missing or retired node. The connector is removed,
  rebound by an explicit user choice, or flagged as a conflict. It never
  renders as if it were still bound.
- **Browser draft recovery after close.** A draft saved locally recovers
  after the tab or browser closes, with its original stable operation IDs,
  so recovery replays the same operations instead of duplicating nodes or
  edits. Recovery works with the server down and with the server restarted.
- **Garbage collection racing new writes.** An object written by an
  in-flight writer between the garbage collection root snapshot and the
  delete pass must survive. Collection rechecks reachability from refs,
  snapshots, reviews, sessions, and evidence before it deletes, and orphans
  from a crash between object write and catalog commit are the only objects
  it may reclaim early.
