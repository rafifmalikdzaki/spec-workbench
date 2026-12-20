"""Offline migration from the legacy SQLite board database into the plan-1 store.

The source is opened read-only and never mutated. A dry run plans every object
and reports what would be written without touching the destination. An apply
writes a new destination, then re-reads it and compares visible board data,
change history, review state, review snapshot digests, and receipts against the
source before it writes the completion marker that a later cutover reads.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections.abc import Iterable, Mapping
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path

from .design import digest as legacy_digest
from .storage.catalog import Catalog
from .storage.object_store import FilesystemObjectStore, ObjectStoreError, digest_bytes
from .storage.scene_store import SceneError, ScenePlan, SceneStore, canonical_json, plan_scene

REVIEW_SCHEMA = 1
MARKER = "MIGRATION.json"
CURSOR = "legacy-board-import"
CREATE_SCOPE = "review-create"
OPERATION_SCOPE = "review-op"


class MigrationError(Exception):
    """The migration could not run at all."""


@dataclass(frozen=True)
class ReviewPlan:
    manifest: bytes
    digest: str
    state: bytes
    state_digest: str


@dataclass(frozen=True)
class ChangePlan:
    record: bytes
    digest: str
    board_id: str
    revision: int
    op_id: str
    actor: str
    created_at: str
    target: str


@dataclass
class Plan:
    scenes: dict[str, ScenePlan] = field(default_factory=dict)
    reviews: dict[str, ReviewPlan] = field(default_factory=dict)
    changes: list[ChangePlan] = field(default_factory=list)
    objects: dict[str, int] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class LegacyData:
    path: Path
    source_digest: str
    boards: dict[str, dict]
    changes: dict[str, list[dict]]
    reviews: dict[str, tuple[str, dict]]
    creations: list[tuple[str, str, str, str]]
    receipts: list[tuple[str, str, str]]
    problems: list[str]


@dataclass(frozen=True)
class MigrationReport:
    source: str
    destination: str
    dry_run: bool
    status: str
    counts: dict[str, int]
    digests: dict[str, dict[str, str]]
    failures: list[str]
    source_digest: str

    @property
    def verified(self) -> bool:
        return not self.failures

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "destination": self.destination,
            "source_digest": self.source_digest,
            "dry_run": self.dry_run,
            "status": self.status,
            "verified": self.verified,
            "counts": self.counts,
            "digests": self.digests,
            "failures": self.failures,
        }


def migrate(source: str | Path, destination: str | Path, *, apply: bool = False) -> MigrationReport:
    """Plan, and optionally write, the migration of ``source`` into ``destination``."""
    source = Path(source)
    destination = Path(destination)
    if apply:
        _require_new_destination(destination)
    legacy = _read_legacy(source)
    plan = _plan(legacy)
    report = _report(legacy, plan, destination, dry_run=not apply, status="planned")
    if not apply:
        return _with_status(report, "planned" if report.verified else "failed")
    if plan.problems:
        return _with_status(report, "failed")
    store = SceneStore(FilesystemObjectStore(destination), Catalog(destination / "catalog.sqlite3"))
    _write(legacy, plan, store)
    failures = _verify(legacy, plan, store)
    if failures:
        return _report(legacy, plan, destination, dry_run=False, status="failed", failures=failures)
    report = _report(legacy, plan, destination, dry_run=False, status="applied")
    _write_marker(destination, report)
    return report


def _require_new_destination(destination: Path) -> None:
    if destination.exists() and (not destination.is_dir() or any(destination.iterdir())):
        raise MigrationError(
            f"Destination {destination} is not an empty directory; an apply writes a new store"
        )


def _read_legacy(source: Path) -> LegacyData:
    if not source.is_file():
        raise MigrationError(f"Legacy database not found: {source}")
    source_digest = digest_bytes(source.read_bytes())
    problems: list[str] = []
    boards: dict[str, dict] = {}
    changes: dict[str, list[dict]] = {}
    reviews: dict[str, tuple[str, dict]] = {}
    creations: list[tuple[str, str, str, str]] = []
    receipts: list[tuple[str, str, str]] = []
    try:
        with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master")}
            if "board_states" in tables:
                for row in db.execute("SELECT id, state FROM board_states ORDER BY id"):
                    try:
                        state = _decode(row["state"])
                    except (TypeError, ValueError) as exc:
                        problems.append(f"board {row['id']}: state is not JSON ({exc})")
                        continue
                    if not isinstance(state, dict) or state.get("id") != row["id"]:
                        problems.append(f"board {row['id']}: state is not a board with that ID")
                        continue
                    boards[row["id"]] = state
            if "board_changes" in tables:
                rows = db.execute(
                    "SELECT board_id, revision, operation_id, operation, actor, created_at, target"
                    " FROM board_changes ORDER BY board_id, revision"
                )
                for row in rows:
                    record = {key: row[key] for key in row.keys()}
                    changes.setdefault(record["board_id"], []).append(record)
            if "board_review" in tables:
                for row in db.execute("SELECT id, board_id, state FROM board_review ORDER BY id"):
                    try:
                        state = _decode(row["state"])
                    except (TypeError, ValueError) as exc:
                        problems.append(f"review {row['id']}: state is not JSON ({exc})")
                        continue
                    if not isinstance(state, dict) or state.get("id") != row["id"]:
                        problems.append(f"review {row['id']}: state is not a review with that ID")
                        continue
                    reviews[row["id"]] = (row["board_id"], state)
            if "board_review_creation" in tables:
                rows = db.execute(
                    "SELECT board_id, op_id, fingerprint, review_id FROM board_review_creation"
                    " ORDER BY board_id, op_id"
                )
                creations = [(row[0], row[1], row[2], row[3]) for row in rows]
            if "board_review_receipt" in tables:
                rows = db.execute(
                    "SELECT review_id, op_id, fingerprint FROM board_review_receipt"
                    " ORDER BY review_id, op_id"
                )
                receipts = [(row[0], row[1], row[2]) for row in rows]
    except sqlite3.DatabaseError as exc:
        raise MigrationError(f"Cannot read legacy database {source}: {exc}") from exc
    return LegacyData(
        path=source,
        source_digest=source_digest,
        boards=boards,
        changes=changes,
        reviews=reviews,
        creations=creations,
        receipts=receipts,
        problems=problems,
    )


def _decode(raw: str):
    return json.loads(raw)


def _plan(legacy: LegacyData) -> Plan:
    plan = Plan(problems=list(legacy.problems))
    for board_id, state in legacy.boards.items():
        try:
            scene = plan_scene(state)
        except SceneError as exc:
            plan.problems.append(f"board {board_id}: {exc}")
            continue
        plan.scenes[board_id] = scene
        _track(plan, scene.digest, len(scene.manifest))
        for part in scene.parts.values():
            _track(plan, part.digest, len(part.data))
    for board_id, records in legacy.changes.items():
        if board_id not in plan.scenes:
            plan.problems.append(f"board {board_id}: change history has no board state")
        for record in records:
            data = canonical_json(record)
            digest = digest_bytes(data)
            _track(plan, digest, len(data))
            plan.changes.append(
                ChangePlan(
                    record=data,
                    digest=digest,
                    board_id=record["board_id"],
                    revision=record["revision"],
                    op_id=record["operation_id"],
                    actor=record["actor"],
                    created_at=record["created_at"],
                    target=record["target"],
                )
            )
    for review_id, (board_id, state) in legacy.reviews.items():
        problem = _review_problem(review_id, board_id, state, plan.scenes)
        if problem:
            plan.problems.append(problem)
            continue
        data = canonical_json(state)
        state_digest = digest_bytes(data)
        manifest = canonical_json(
            {
                "schema": REVIEW_SCHEMA,
                "kind": "review",
                "id": review_id,
                "board_id": board_id,
                "digest": state["digest"],
                "parts": {"state": {"digest": state_digest, "size": len(data)}},
            }
        )
        plan.reviews[review_id] = ReviewPlan(
            manifest=manifest,
            digest=digest_bytes(manifest),
            state=data,
            state_digest=state_digest,
        )
        _track(plan, digest_bytes(manifest), len(manifest))
        _track(plan, state_digest, len(data))
    for board_id, op_id, _fingerprint, review_id in legacy.creations:
        if review_id not in plan.reviews or board_id not in plan.scenes:
            plan.problems.append(f"creation receipt {board_id}/{op_id} names no migrated review")
    for review_id, op_id, _fingerprint in legacy.receipts:
        if review_id not in plan.reviews:
            plan.problems.append(f"operation receipt {review_id}/{op_id} names no migrated review")
    return plan


def _review_problem(review_id: str, board_id: str, state: dict, scenes: Mapping) -> str | None:
    try:
        snapshot = state["snapshot"]
        pinned = snapshot["board"]
    except (KeyError, TypeError):
        return f"review {review_id}: state has no pinned board snapshot"
    if pinned.get("id") != board_id:
        return f"review {review_id}: row says board {board_id}, snapshot says {pinned.get('id')}"
    if board_id not in scenes:
        return f"review {review_id}: board {board_id} has no migrated state"
    try:
        recomputed = legacy_digest(snapshot)
    except (TypeError, ValueError) as exc:
        return f"review {review_id}: pinned snapshot is not encodable ({exc})"
    if recomputed != state.get("digest"):
        return f"review {review_id}: stored digest does not match its pinned snapshot"
    return None


def _track(plan: Plan, digest: str, size: int) -> None:
    plan.objects[digest] = size


def _write(legacy: LegacyData, plan: Plan, store: SceneStore) -> None:
    """Store every object, then index all of it in one catalog transaction."""
    with store.catalog.transaction() as db:
        for state in legacy.boards.values():
            store.write_scene(state, db=db)
        for review_id, review in plan.reviews.items():
            store.objects.put_if_absent(review.manifest)
            store.objects.put_if_absent(review.state)
            store.catalog.record_object(db, review.digest, len(review.manifest))
            store.catalog.record_object(db, review.state_digest, len(review.state))
            store.catalog.record_snapshot(
                db, review.digest, "review", {"state": review.state_digest}
            )
            store.catalog.set_ref(db, f"review:{review_id}", review.digest)
        for change in plan.changes:
            store.objects.put_if_absent(change.record)
            store.catalog.record_object(db, change.digest, len(change.record))
            store.catalog.record_change(
                db,
                change.board_id,
                change.revision,
                change.op_id,
                change.actor,
                change.created_at,
                change.target,
                change.digest,
            )
        for board_id, op_id, fingerprint, review_id in legacy.creations:
            store.catalog.record_receipt(db, CREATE_SCOPE, board_id, op_id, fingerprint, review_id)
        for review_id, op_id, fingerprint in legacy.receipts:
            store.catalog.record_receipt(db, OPERATION_SCOPE, review_id, op_id, fingerprint)
        store.catalog.set_cursor(db, CURSOR, legacy.source_digest)


def _verify(legacy: LegacyData, plan: Plan, store: SceneStore) -> list[str]:
    """Re-read the destination and compare it with the legacy source."""
    failures: list[str] = []
    for digest in sorted(plan.objects):
        try:
            store.objects.get(digest)
        except ObjectStoreError as exc:
            failures.append(f"object {digest}: {exc}")
    for board_id, state in legacy.boards.items():
        failures.extend(_verify_board(board_id, state, store))
    for review_id, (board_id, state) in legacy.reviews.items():
        failures.extend(_verify_review(review_id, board_id, state, plan, store))
    failures.extend(_verify_changes(legacy, store))
    failures.extend(_verify_receipts(legacy, store))
    with store.catalog.read() as db:
        cursor = store.catalog.cursor(db, CURSOR)
    if cursor != legacy.source_digest:
        failures.append(
            f"cursor {CURSOR} records {cursor}, the source hashes to {legacy.source_digest}"
        )
    return failures


def _verify_board(board_id: str, state: dict, store: SceneStore) -> list[str]:
    digest = store.latest(board_id)
    if digest is None:
        return [f"board {board_id}: the destination has no scene ref"]
    problems = [f"board {board_id}: {problem}" for problem in store.verify(digest)]
    try:
        loaded = store.load_scene(digest)
    except SceneError as exc:
        return [*problems, f"board {board_id}: {exc}"]
    if loaded != state:
        problems.append(
            f"board {board_id}: scene differs from the legacy state at {_diff(loaded, state)}"
        )
    return problems


def _verify_review(
    review_id: str, board_id: str, state: dict, plan: Plan, store: SceneStore
) -> list[str]:
    with store.catalog.read() as db:
        digest = store.catalog.ref(db, f"review:{review_id}")
    if digest is None:
        return [f"review {review_id}: the destination has no review ref"]
    if digest != plan.reviews[review_id].digest:
        return [
            f"review {review_id}: ref points at {digest}, planned {plan.reviews[review_id].digest}"
        ]
    try:
        manifest = json.loads(store.objects.get(digest))
        stored = json.loads(store.objects.get(manifest["parts"]["state"]["digest"]))
    except (ObjectStoreError, ValueError, KeyError, TypeError) as exc:
        return [f"review {review_id}: {exc}"]
    problems = []
    if manifest.get("board_id") != board_id or manifest.get("digest") != state.get("digest"):
        problems.append(f"review {review_id}: manifest does not match the legacy review header")
    if stored != state:
        differing = _diff(stored, state)
        problems.append(
            f"review {review_id}: stored state differs from the legacy state at {differing}"
        )
    if legacy_digest(stored["snapshot"]) != stored.get("digest"):
        problems.append(f"review {review_id}: stored snapshot does not hash to its recorded digest")
    return problems


def _verify_changes(legacy: LegacyData, store: SceneStore) -> list[str]:
    failures = []
    with store.catalog.read() as db:
        for board_id, records in legacy.changes.items():
            stored = []
            for row in store.catalog.changes(db, board_id):
                try:
                    stored.append(json.loads(store.objects.get(row["object"])))
                except (ObjectStoreError, ValueError) as exc:
                    failures.append(f"change {board_id}@{row['revision']}: {exc}")
            if stored != records:
                failures.append(
                    f"board {board_id}: change history differs ({len(stored)} stored, "
                    f"{len(records)} in the source)"
                )
    return failures


def _verify_receipts(legacy: LegacyData, store: SceneStore) -> list[str]:
    with store.catalog.read() as db:
        created = [
            (row["scope_id"], row["op_id"], row["fingerprint"], row["result"])
            for row in store.catalog.receipts(db, CREATE_SCOPE)
        ]
        operations = [
            (row["scope_id"], row["op_id"], row["fingerprint"])
            for row in store.catalog.receipts(db, OPERATION_SCOPE)
        ]
    failures = []
    if sorted(created) != sorted(legacy.creations):
        failures.append("creation receipts differ from the legacy board_review_creation rows")
    if sorted(operations) != sorted(legacy.receipts):
        failures.append("operation receipts differ from the legacy board_review_receipt rows")
    return failures


def _diff(stored: Mapping, expected: Mapping) -> list[str]:
    return sorted(
        key for key in set(stored) | set(expected) if stored.get(key) != expected.get(key)
    )


def _report(
    legacy: LegacyData,
    plan: Plan,
    destination: Path,
    *,
    dry_run: bool,
    status: str,
    failures: Iterable[str] | None = None,
) -> MigrationReport:
    return MigrationReport(
        source=str(legacy.path),
        destination=str(destination),
        dry_run=dry_run,
        status=status,
        counts={
            "boards": len(plan.scenes),
            "changes": len(plan.changes),
            "reviews": len(plan.reviews),
            "creation_receipts": len(legacy.creations),
            "review_receipts": len(legacy.receipts),
            "objects": len(plan.objects),
        },
        digests={
            "boards": {board_id: scene.digest for board_id, scene in plan.scenes.items()},
            "reviews": {review_id: review.digest for review_id, review in plan.reviews.items()},
        },
        failures=list(plan.problems if failures is None else failures),
        source_digest=legacy.source_digest,
    )


def _with_status(report: MigrationReport, status: str) -> MigrationReport:
    return MigrationReport(
        source=report.source,
        destination=report.destination,
        dry_run=report.dry_run,
        status=status,
        counts=report.counts,
        digests=report.digests,
        failures=report.failures,
        source_digest=report.source_digest,
    )


def _write_marker(destination: Path, report: MigrationReport) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    (destination / MARKER).write_text(json.dumps(report.to_dict(), indent=2, sort_keys=True) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m spec_workbench.migration",
        description="Migrate a legacy board database into the plan-1 store.",
    )
    parser.add_argument("--source", required=True, help="Legacy boards SQLite database")
    parser.add_argument("--destination", required=True, help="New store root")
    parser.add_argument("--apply", action="store_true", help="Write the destination")
    arguments = parser.parse_args(argv)
    try:
        report = migrate(arguments.source, arguments.destination, apply=arguments.apply)
    except MigrationError as exc:
        print(json.dumps({"error": str(exc)}, indent=2), file=sys.stderr)
        return 2
    print(json.dumps(report.to_dict(), indent=2, sort_keys=True))
    return 0 if report.verified else 1


if __name__ == "__main__":
    raise SystemExit(main())
