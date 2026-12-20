# ADR 0005: Hybrid catalog and object store

- Status: Accepted
- Date: 2026-12-20
- Owners: spec-workbench maintainers

## Context

ADR 0001 kept one JSON document per board in `board_states` and deferred a
storage migration until a measured workload crossed one of its triggers: a
board exceeding 2,000 live items or 500 KB of serialized state, a read, edit,
or overview p95 above 25 ms in production-like use, or sustained write
contention causing user-visible conflicts or timeouts. Its local benchmark
already showed the shape of the cost. At 500 items the whole document was
136,677 bytes, a read cost 1.55 ms at p95, and a single edit cost 4.71 ms at
p95. Those numbers were small, but every read loaded and parsed the whole
document and every write loaded it, mutated it in memory, and wrote it back
inside `BEGIN IMMEDIATE`. Cost grows with the whole board rather than with the
changed item, and write amplification grows with board size even when one
field changes.

Two further limits sit outside the measured triggers. The server generates its
session secret in process memory at startup (`secrets.token_bytes(32)` in
`make_server`), and session tokens are HMACs derived from that secret, so a
restart invalidates every issued token and forces clients to re-authenticate
against a secret that no longer exists. And large payloads (evidence, traces,
assets, review exports) have no storage lifecycle of their own. They either
ride inside board state or stay outside the store entirely, so neither
deduplication nor garbage collection can reason about them.

## Decision

Split storage into a small transactional catalog and a content-addressed
object store. The two halves have different jobs and different lifecycles.

**The catalog stays in SQLite.** It owns the small, mutable, transactional
state: refs naming the current digest for each branch or board, operation
receipts, indexes, auth sessions, and sync cursors. Auth sessions move into
the catalog so a restart no longer invalidates tokens through a lost
in-process secret. The catalog is the only place where refs move, and a ref
move is a compare-and-swap against the expected previous digest.

**Immutable objects hold the content.** Every object is addressed by its
SHA-256 digest and never changes after it is written. Objects hold scene
manifests and scene parts, snapshots, review payloads, evidence, traces,
assets, exports, and work sessions. Identical content deduplicates by
construction, because equal bytes have equal digests.

**One interface, two backends.** A local filesystem backend serves the
single-host case. An S3-compatible backend serves shared deployments. Both
sit behind the same object interface (`put`, `get`, `exists`,
`put_if_absent`), so callers never branch on where an object lives. The
interface returns the SHA-256 digest of the stored bytes.

**Write order is fixed.** Objects are written before the catalog commit that
moves a ref to point at them. A ref never names an object that is not yet
durable. The reverse order would let a crash leave a catalog pointing at
missing content. The cost of this order is orphan objects after a crash
between the object write and the catalog commit. Orphans are unreachable,
hold no ref, and are reclaimable by garbage collection.

**Garbage collection starts from roots.** Live objects are exactly the ones
reachable from refs, snapshots, reviews, sessions, and evidence. Anything
not reachable from one of those roots is a candidate for deletion. A
collection run must snapshot the root set before it deletes, so an object
written by a concurrent writer after the snapshot is not collected out from
under a commit that is about to reference it.

**Sync is async only in this release.** Push and pull move objects by digest.
Branch refs move by compare-and-swap, so a stale writer fails the swap
instead of overwriting a newer ref. Concurrent edits merge three-way at
field level against the common ancestor, and conflicts stay explicit for a
human to resolve. There is no real-time multiplayer, no CRDT, and no
last-writer-wins anywhere in this design. A conflict is data, not a condition
to paper over with a clock.

**Schema 1 stays.** This redesign changes where bytes live, not the process
schema. The core treats processes and workflows as data read from the
manifest rather than as a fixed tuple, so ADR 0002 schema 2 can land later
without another storage rewrite. Storage work must not smuggle in a schema
migration.

## Options considered

1. **Clean v2 with import only.** Rejected. Replacing the store behind an
   import-only boundary forces a flag day, discards live operational state
   (receipts, sessions, cursors) that import does not carry, and still says
   nothing about sync, deduplication, or garbage collection. It trades a
   bounded migration for a total one.
2. **Canvas-only layer over the current store.** Rejected. A new canvas
   engine on top of whole-document JSON keeps the write amplification ADR
   0001 measured, keeps in-process session secrets, and gives large payloads
   no lifecycle. It spends the redesign budget on the surface and leaves
   every storage trigger one growth step away.
3. **Normalized tables as the whole answer.** Rejected as a whole answer.
   Normalized tables reduce write amplification for structured items, but
   they require a transactional rewrite of export, history, conflicts,
   rollback, and the board state-machine model, and they still store binary
   payloads awkwardly inside the database. Indexed tables remain useful
   inside the catalog. They are not the store for content.

## Migration constraints

- Migration is offline. It reads the old database, writes the new catalog and
  object store, and never mutates the source database. The old file is the
  rollback.
- Before any switch, verification covers IDs, revisions, retired IDs,
  operation receipts, and review digests. A mismatch blocks the switch. No
  partial switch is permitted.
- No dual writes. The old store and the new store are never written in the
  same operation. One store is authoritative at a time, and the switch is a
  single cutover after verification passes.
- Export compatibility is preserved. Existing board and review exports keep
  working, and an export written before the migration imports into the new
  store without changing visible fields.
- `tests/test_board_state_machine.py` and the TLA+ board model keep their
  guarantees at the operation boundary. Revision, receipt, retired-ID, and
  field-version rules survive the storage change, or the model and tests are
  updated in the same unit with the reason recorded.
- Objects land before the catalog commit that references them, in migration
  as in normal writes. Verified counts and digests are checked against the
  source before the catalog is allowed to point at migrated objects.

## Open questions

- What grace period protects objects written by an in-flight writer between
  the root snapshot and the delete pass of a garbage collection run?
- How long do unreachable objects survive after a crash between object write
  and catalog commit, and does collection need a distinct orphan sweep from
  ordinary unreachable-object collection?
- Does field-level three-way merge need a defined rule for scene part
  ordering and connector endpoints, or do those stay explicit conflicts?
- What retention applies to superseded scene parts that no snapshot, review,
  or session still roots, and who may shorten it?
