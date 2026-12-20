"""Local push sync from one store directory to another.

Objects are copied by digest, snapshot index rows are recorded once every
part they name is present, and refs move only when the destination ref is
absent, equal, or a strict ancestor of the source ref. A destination ref
that has diverged is reported as a conflict and left untouched. Running
the same sync again copies nothing and moves no refs.
"""

from __future__ import annotations

import json
from pathlib import Path

from .storage.object_store import ObjectStoreError
from .workspace_service import WorkspaceService

__all__ = ["SyncError", "SyncReport", "sync_stores"]


class SyncError(ValueError):
    """A local store sync could not run."""


class SyncReport(dict):
    """Sync counters, readable as a dict or by attribute."""

    def __init__(
        self,
        *,
        objects_copied: int = 0,
        objects_present: int = 0,
        refs_moved: int = 0,
        refs_skipped: int = 0,
        conflicts: list[dict] | None = None,
    ):
        self.objects_copied = objects_copied
        self.objects_present = objects_present
        self.refs_moved = refs_moved
        self.refs_skipped = refs_skipped
        self.conflicts = [] if conflicts is None else conflicts
        super().__init__(
            objects_copied=self.objects_copied,
            objects_present=self.objects_present,
            refs_moved=self.refs_moved,
            refs_skipped=self.refs_skipped,
            conflicts=self.conflicts,
        )

    def to_dict(self) -> dict:
        return dict(self)


def _resolve(path) -> Path:
    return Path(path).expanduser().resolve()


def _snapshot_manifest(service, digest):
    try:
        manifest = json.loads(service.objects.get(digest))
    except (ObjectStoreError, ValueError):
        return None
    return manifest if isinstance(manifest, dict) else None


def _ancestors(service, head):
    chain = []
    seen = set()
    digest = head
    while isinstance(digest, str) and digest not in seen:
        manifest = _snapshot_manifest(service, digest)
        if manifest is None:
            break
        seen.add(digest)
        chain.append(digest)
        digest = manifest.get("parent")
    return chain


def _is_strict_ancestor(service, ref_name, destination_digest, source_digest):
    if destination_digest is None or destination_digest == source_digest:
        return False
    with service.catalog.read() as db:
        source_kind = service.catalog.snapshot_kind(db, source_digest)
        latest = service.catalog.ref(db, "snapshots/latest")
    if source_kind == "workspace-snapshot":
        return destination_digest in _ancestors(service, source_digest)[1:]
    if ref_name.startswith("board:") and latest is not None:
        board_id = ref_name.removeprefix("board:")
        for snapshot_digest in _ancestors(service, latest):
            manifest = _snapshot_manifest(service, snapshot_digest)
            if manifest is None:
                continue
            boards = manifest.get("boards")
            if isinstance(boards, dict) and boards.get(board_id) == destination_digest:
                return True
    return False


def sync_stores(source_dir, destination_dir) -> SyncReport:
    if source_dir is None or str(source_dir).strip() == "":
        raise SyncError("A source store directory is required")
    if destination_dir is None or str(destination_dir).strip() == "":
        raise SyncError("A destination store directory is required")
    source_path = _resolve(source_dir)
    destination_path = _resolve(destination_dir)
    if source_path == destination_path:
        raise SyncError("Source and destination stores must be different directories")
    if not source_path.is_dir():
        raise SyncError(f"Source store not found: {source_path}")
    if destination_path.exists() and not destination_path.is_dir():
        raise SyncError(f"Destination is not a directory: {destination_path}")

    source = WorkspaceService(source_path)
    destination = WorkspaceService(destination_path)

    with source.catalog.read() as db:
        object_rows = [
            (row["digest"], row["size"])
            for row in db.execute("SELECT digest, size FROM objects ORDER BY digest")
        ]
        snapshot_rows = [
            (row["digest"], row["kind"])
            for row in db.execute("SELECT digest, kind FROM snapshots ORDER BY digest")
        ]
        snapshots = []
        for digest, kind in snapshot_rows:
            snapshots.append((digest, kind, source.catalog.snapshot_parts(db, digest)))
        source_refs = dict(source.catalog.list_refs(db))

    objects_copied = 0
    objects_present = 0
    to_register = []
    for digest, size in object_rows:
        present = False
        try:
            if destination.objects.exists(digest):
                destination.objects.get(digest)
                present = True
        except ObjectStoreError:
            present = False
        if present:
            objects_present += 1
            to_register.append((digest, size))
            continue
        data = source.objects.get(digest)
        copied_digest = destination.objects.put(data)
        if copied_digest != digest:
            raise SyncError(f"Object {digest} copied as {copied_digest}")
        objects_copied += 1
        to_register.append((digest, len(data)))

    with destination.catalog.read() as db:
        destination_refs = dict(destination.catalog.list_refs(db))

    refs_moved = 0
    refs_skipped = 0
    conflicts = []
    refs_to_set = {}
    for ref_name in sorted(source_refs):
        source_digest = source_refs[ref_name]
        destination_digest = destination_refs.get(ref_name)
        if destination_digest is None:
            refs_to_set[ref_name] = source_digest
            refs_moved += 1
        elif destination_digest == source_digest:
            refs_skipped += 1
        elif _is_strict_ancestor(source, ref_name, destination_digest, source_digest):
            refs_to_set[ref_name] = source_digest
            refs_moved += 1
        else:
            conflicts.append(
                {
                    "ref": ref_name,
                    "destination": destination_digest,
                    "source": source_digest,
                }
            )

    with destination.catalog.transaction() as db:
        for digest, size in to_register:
            destination.catalog.record_object(db, digest, size)
        for digest, kind, parts in snapshots:
            required = {digest, *parts.values()}
            if all(destination.objects.exists(required_digest) for required_digest in required):
                for required_digest in required:
                    destination.catalog.record_object(
                        db, required_digest, len(destination.objects.get(required_digest))
                    )
                destination.catalog.record_snapshot(db, digest, kind, parts)
        for ref_name in sorted(refs_to_set):
            destination.catalog.set_ref(db, ref_name, refs_to_set[ref_name])

    return SyncReport(
        objects_copied=objects_copied,
        objects_present=objects_present,
        refs_moved=refs_moved,
        refs_skipped=refs_skipped,
        conflicts=conflicts,
    )
