"""Workspace snapshots over the catalog and object store.

A snapshot pins the current scene digest of every board under one immutable
manifest object. The manifest is the snapshot digest, and the catalog indexes
it as a ``workspace-snapshot`` whose parts are the board scenes plus the
manifest itself. Objects land before the catalog commit that moves
``snapshots/latest``, so a crash leaves an orphan rather than a dangling ref.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from .storage.catalog import Catalog
from .storage.object_store import (
    FilesystemObjectStore,
    InvalidDigest,
    ObjectCorrupted,
    ObjectNotFound,
    ObjectStoreError,
    valid_digest,
)
from .storage.scene_store import SceneStore, canonical_json

SNAPSHOT_SCHEMA = 1
SNAPSHOT_KIND = "workspace-snapshot"
LATEST_REF = "snapshots/latest"
MANIFEST_PART = "manifest"


class VersioningError(Exception):
    """A versioning operation could not run."""


class SnapshotNotFound(VersioningError):
    """No workspace snapshot is stored under the requested digest."""


class SnapshotCorrupted(VersioningError):
    """A workspace snapshot manifest is missing, unreadable, or inconsistent."""


class StoreVersioning:
    """Snapshot, list, and show workspace states in one store directory."""

    def __init__(self, store_directory: str | Path):
        self.directory = Path(store_directory)
        self.root = self.directory
        self.directory.mkdir(parents=True, exist_ok=True)
        self.objects = FilesystemObjectStore(self.directory)
        self.object_store = self.objects
        self.catalog = Catalog(self.directory / "catalog.sqlite3")
        self.scenes = SceneStore(self.objects, self.catalog)
        self.scene_store = self.scenes

    def snapshot(self, message: str, actor_id: str) -> dict:
        """Pin every current board head under a new workspace snapshot."""
        if not isinstance(message, str) or not message.strip():
            raise VersioningError("A snapshot needs a message")
        if not isinstance(actor_id, str) or not actor_id.strip():
            raise VersioningError("A snapshot needs an actor")
        with self.catalog.read() as db:
            refs = self.catalog.list_refs(db, "board:")
        boards = {}
        for ref_name, digest in sorted(refs.items()):
            board_id = ref_name.removeprefix("board:")
            if board_id == MANIFEST_PART:
                raise VersioningError("A board ID cannot be 'manifest' in a workspace snapshot")
            boards[board_id] = digest
        sizes = {}
        for board_id, digest in boards.items():
            try:
                sizes[digest] = len(self.objects.get(digest))
            except ObjectStoreError as exc:
                raise SnapshotCorrupted(
                    f"Board {board_id} head {digest} is not stored correctly: {exc}"
                ) from exc
        created_at = datetime.now(UTC).isoformat()
        manifest = {
            "schema": SNAPSHOT_SCHEMA,
            "kind": SNAPSHOT_KIND,
            "created_at": created_at,
            "message": message,
            "actor": actor_id,
            "boards": boards,
        }
        data = canonical_json(manifest)
        digest = self.objects.put_if_absent(data)
        parts = dict(boards)
        parts[MANIFEST_PART] = digest
        with self.catalog.transaction() as db:
            self.catalog.record_object(db, digest, len(data))
            for scene_digest, size in sizes.items():
                self.catalog.record_object(db, scene_digest, size)
            self.catalog.record_snapshot(db, digest, SNAPSHOT_KIND, parts)
            self.catalog.set_ref(db, LATEST_REF, digest)
        return {
            "digest": digest,
            "kind": SNAPSHOT_KIND,
            "created_at": created_at,
            "message": message,
            "actor": actor_id,
            "board_count": len(boards),
            "boards": boards,
        }

    def list_snapshots(self) -> list[dict]:
        """Return every workspace snapshot in creation order, oldest first."""
        with self.catalog.read() as db:
            rows = db.execute(
                "SELECT digest FROM snapshots WHERE kind = ? ORDER BY created_at, rowid",
                (SNAPSHOT_KIND,),
            ).fetchall()
        snapshots = []
        for row in rows:
            digest = row["digest"]
            manifest = self._manifest(digest)
            snapshots.append(
                {
                    "digest": digest,
                    "kind": SNAPSHOT_KIND,
                    "created_at": manifest["created_at"],
                    "message": manifest["message"],
                    "actor": manifest["actor"],
                    "board_count": len(manifest["boards"]),
                    "boards": dict(manifest["boards"]),
                }
            )
        return snapshots

    def show_snapshot(self, digest: str) -> dict:
        """Return one snapshot with the board header each pinned scene records."""
        try:
            valid_digest(digest)
        except InvalidDigest as exc:
            raise SnapshotNotFound(f"Unknown snapshot: {digest!r}") from exc
        with self.catalog.read() as db:
            kind = self.catalog.snapshot_kind(db, digest)
            parts = self.catalog.snapshot_parts(db, digest) if kind is not None else {}
        if kind != SNAPSHOT_KIND:
            raise SnapshotNotFound(f"Unknown snapshot: {digest}")
        manifest = self._manifest(digest)
        board_parts = {
            name: object_digest for name, object_digest in parts.items() if name != MANIFEST_PART
        }
        if parts.get(MANIFEST_PART) != digest or board_parts != manifest["boards"]:
            raise SnapshotCorrupted(f"Snapshot {digest} parts do not match its manifest")
        board_heads = [
            self._board_head(board_id, scene_digest)
            for board_id, scene_digest in sorted(manifest["boards"].items())
        ]
        return {
            "digest": digest,
            "kind": SNAPSHOT_KIND,
            "created_at": manifest["created_at"],
            "message": manifest["message"],
            "actor": manifest["actor"],
            "board_count": len(manifest["boards"]),
            "boards": dict(manifest["boards"]),
            "board_heads": board_heads,
        }

    def _manifest(self, digest: str) -> dict:
        try:
            raw = self.objects.get(digest)
        except ObjectNotFound as exc:
            raise SnapshotCorrupted(f"Snapshot manifest {digest} is not stored") from exc
        except ObjectCorrupted as exc:
            raise SnapshotCorrupted(f"Snapshot manifest {digest} is corrupt") from exc
        try:
            manifest = json.loads(raw)
        except ValueError as exc:
            raise SnapshotCorrupted(f"Snapshot manifest {digest} is not JSON") from exc
        boards = manifest.get("boards") if isinstance(manifest, dict) else None
        if (
            not isinstance(manifest, dict)
            or manifest.get("schema") != SNAPSHOT_SCHEMA
            or manifest.get("kind") != SNAPSHOT_KIND
            or not isinstance(manifest.get("created_at"), str)
            or not isinstance(manifest.get("message"), str)
            or not isinstance(manifest.get("actor"), str)
            or not isinstance(boards, dict)
            or any(not isinstance(board_id, str) or not board_id for board_id in boards)
            or any(not isinstance(scene_digest, str) for scene_digest in boards.values())
        ):
            raise SnapshotCorrupted(f"Snapshot manifest {digest} is not a workspace snapshot")
        for scene_digest in boards.values():
            try:
                valid_digest(scene_digest)
            except InvalidDigest as exc:
                raise SnapshotCorrupted(
                    f"Snapshot manifest {digest} names an invalid scene digest"
                ) from exc
        return manifest

    def _board_head(self, board_id: str, digest: str) -> dict:
        try:
            manifest = json.loads(self.objects.get(digest))
        except ObjectNotFound as exc:
            raise SnapshotCorrupted(f"Scene {digest} for board {board_id} is not stored") from exc
        except ObjectCorrupted as exc:
            raise SnapshotCorrupted(f"Scene {digest} for board {board_id} is corrupt") from exc
        except ValueError as exc:
            raise SnapshotCorrupted(f"Scene {digest} for board {board_id} is not JSON") from exc
        board = manifest.get("board") if isinstance(manifest, dict) else None
        if (
            not isinstance(manifest, dict)
            or manifest.get("kind") != "scene"
            or not isinstance(board, dict)
            or board.get("id") != board_id
            or not isinstance(board.get("title"), str)
            or type(board.get("revision")) is not int
        ):
            raise SnapshotCorrupted(f"Scene {digest} for board {board_id} is not a scene manifest")
        return {
            "id": board_id,
            "digest": digest,
            "title": board["title"],
            "kind": board.get("kind"),
            "revision": board["revision"],
        }
