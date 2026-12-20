"""Workspace snapshots over the catalog and object store.

A snapshot pins the current scene digest of every board under one immutable
manifest object. The manifest is the snapshot digest, and the catalog indexes
it as a ``workspace-snapshot`` whose parts are the board scenes plus the
manifest itself. Objects land before the catalog commit that moves
``snapshots/latest``, so a crash leaves an orphan rather than a dangling ref.

Snapshots taken on a branch record that branch and the previous head of the
same branch as ``parent``. Branch heads are catalog refs under
``branches/<name>`` and ``snapshots/latest`` always tracks the current branch
head. The current branch name lives in a sync cursor, so switching branches
is a ref move inside one catalog transaction and never writes new objects.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from .identifiers import is_identifier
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

SNAPSHOT_SCHEMA = 2
SNAPSHOT_SCHEMA_V1 = 1
SNAPSHOT_KIND = "workspace-snapshot"
LATEST_REF = "snapshots/latest"
MANIFEST_PART = "manifest"
DEFAULT_BRANCH = "main"
BRANCH_REF_PREFIX = "branches/"
CURRENT_BRANCH_CURSOR = "branch/current"
_BRANCH_EXISTS_PREFIX = "branch-exists:"


class VersioningError(Exception):
    """A versioning operation could not run."""


class SnapshotNotFound(VersioningError):
    """No workspace snapshot is stored under the requested digest."""


class SnapshotCorrupted(VersioningError):
    """A workspace snapshot manifest is missing, unreadable, or inconsistent."""


class BranchNotFound(VersioningError):
    """No branch with the requested name exists in the store."""


class BranchExists(VersioningError):
    """A branch with the requested name already exists in the store."""


class InvalidBranchName(VersioningError):
    """A branch name does not follow the identifier rules."""


class BoardNotInSnapshot(VersioningError):
    """The requested board is not pinned in the requested snapshot."""


def _valid_branch_name(value) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and not value.startswith(".")
        and "/" not in value
        and "\\" not in value
        and is_identifier(value)
    )


def _validate_branch_name(value) -> str:
    if not _valid_branch_name(value):
        raise InvalidBranchName(f"Invalid branch name: {value!r}")
    return value


def _branch_ref(name: str) -> str:
    return f"{BRANCH_REF_PREFIX}{name}"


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
        """Pin every current board head under a new workspace snapshot.

        The manifest records the current branch and that branch's previous
        head as ``parent``. ``snapshots/latest`` moves to the new snapshot, as
        does the current branch ref, except that ``main`` stays implicit with
        no ref row until another branch exists.
        """
        if not isinstance(message, str) or not message.strip():
            raise VersioningError("A snapshot needs a message")
        if not isinstance(actor_id, str) or not actor_id.strip():
            raise VersioningError("A snapshot needs an actor")
        with self.catalog.read() as db:
            refs = self.catalog.list_refs(db, "board:")
            branch = self._current_branch(db)
            parent = self._branch_head(db, branch)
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
            "branch": branch,
            "parent": parent,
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
            if branch != DEFAULT_BRANCH:
                self.catalog.set_ref(db, _branch_ref(branch), digest)
            elif self.catalog.ref(db, _branch_ref(DEFAULT_BRANCH)) is not None or (
                set(self._known_branches(db)) - {DEFAULT_BRANCH}
            ):
                self.catalog.set_ref(db, _branch_ref(DEFAULT_BRANCH), digest)
            self.catalog.set_ref(db, LATEST_REF, digest)
        return {
            "digest": digest,
            "kind": SNAPSHOT_KIND,
            "schema": SNAPSHOT_SCHEMA,
            "created_at": created_at,
            "message": message,
            "actor": actor_id,
            "branch": branch,
            "parent": parent,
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
                    "schema": manifest["schema"],
                    "created_at": manifest["created_at"],
                    "message": manifest["message"],
                    "actor": manifest["actor"],
                    "branch": manifest["branch"],
                    "parent": manifest["parent"],
                    "board_count": len(manifest["boards"]),
                    "boards": dict(manifest["boards"]),
                }
            )
        return snapshots

    def show_snapshot(self, digest: str) -> dict:
        """Return one snapshot with the board header each pinned scene records."""
        with self.catalog.read() as db:
            manifest = self._load_snapshot(db, digest)
        board_heads = [
            self._board_head(board_id, scene_digest)
            for board_id, scene_digest in sorted(manifest["boards"].items())
        ]
        return {
            "digest": digest,
            "kind": SNAPSHOT_KIND,
            "schema": manifest["schema"],
            "created_at": manifest["created_at"],
            "message": manifest["message"],
            "actor": manifest["actor"],
            "branch": manifest["branch"],
            "parent": manifest["parent"],
            "board_count": len(manifest["boards"]),
            "boards": dict(manifest["boards"]),
            "board_heads": board_heads,
        }

    def current_branch(self) -> str:
        """Return the branch snapshots are taken on, ``main`` by default."""
        with self.catalog.read() as db:
            return self._current_branch(db)

    def list_branches(self) -> list[dict]:
        """Return every branch with its head, parent-walk count, and current flag."""
        with self.catalog.read() as db:
            current = self._current_branch(db)
            names = self._known_branches(db)
            heads = {name: self._branch_head(db, name) for name in names}
        return [self._branch_entry(name, heads[name], current) for name in names]

    def create_branch(self, name: str, from_snapshot: str | None = None) -> dict:
        """Create a branch at ``from_snapshot`` or at the current branch head.

        Creating the first branch other than ``main`` materializes the
        ``branches/main`` ref at main's head, so main never moves implicitly
        afterward. A branch created before any snapshot exists is recorded as
        a cursor row until its first snapshot gives it a ref.
        """
        _validate_branch_name(name)
        with self.catalog.transaction() as db:
            current = self._current_branch(db)
            known = self._known_branches(db)
            if name in known:
                raise BranchExists(f"Branch already exists: {name!r}")
            if from_snapshot is not None:
                self._load_snapshot(db, from_snapshot)
                source = from_snapshot
            else:
                source = self._branch_head(db, current)
            if not (set(known) - {DEFAULT_BRANCH}):
                main_head = self._branch_head(db, DEFAULT_BRANCH)
                if main_head is not None:
                    self.catalog.set_ref(db, _branch_ref(DEFAULT_BRANCH), main_head)
            if source is not None:
                self.catalog.set_ref(db, _branch_ref(name), source)
            else:
                self.catalog.set_cursor(db, f"{_BRANCH_EXISTS_PREFIX}{name}", "1")
            return self._branch_entry(name, source, current)

    def switch_branch(self, name: str) -> dict:
        """Move every board ref to the target branch head in one transaction.

        Boards absent from the target snapshot lose their ref, but no object
        is deleted. Switching to the current branch is a no-op. No snapshot
        is created.
        """
        _validate_branch_name(name)
        with self.catalog.read() as db:
            current = self._current_branch(db)
            if name not in self._known_branches(db):
                raise BranchNotFound(f"Unknown branch: {name!r}")
            head = self._branch_head(db, name)
            target_boards = {} if head is None else dict(self._load_snapshot(db, head)["boards"])
        if name == current:
            return {
                **self._branch_entry(name, head, current),
                "previous_branch": current,
                "current_branch": name,
            }
        with self.catalog.transaction() as db:
            for ref_name in self.catalog.list_refs(db, "board:"):
                if ref_name.removeprefix("board:") not in target_boards:
                    db.execute("DELETE FROM refs WHERE name = ?", (ref_name,))
            for board_id, scene_digest in sorted(target_boards.items()):
                self.catalog.set_ref(db, SceneStore.ref_name(board_id), scene_digest)
            self.catalog.set_cursor(db, CURRENT_BRANCH_CURSOR, name)
            if head is not None:
                self.catalog.set_ref(db, LATEST_REF, head)
            else:
                db.execute("DELETE FROM refs WHERE name = ?", (LATEST_REF,))
        return {
            **self._branch_entry(name, head, name),
            "previous_branch": current,
            "current_branch": name,
        }

    def restore_board(self, board_id: str, snapshot_digest: str) -> dict:
        """Set one board ref to the digest pinned for it in a snapshot.

        Only that board ref moves. No snapshot is created, so the next
        snapshot captures the restored board.
        """
        with self.catalog.read() as db:
            manifest = self._load_snapshot(db, snapshot_digest)
        boards = manifest["boards"]
        if not isinstance(board_id, str) or board_id not in boards:
            raise BoardNotInSnapshot(f"Board {board_id!r} is not in snapshot {snapshot_digest!r}")
        scene_digest = boards[board_id]
        with self.catalog.transaction() as db:
            self.catalog.set_ref(db, SceneStore.ref_name(board_id), scene_digest)
        return {
            "board_id": board_id,
            "snapshot_digest": snapshot_digest,
            "scene_digest": scene_digest,
            "digest": scene_digest,
        }

    def _current_branch(self, db) -> str:
        name = self.catalog.cursor(db, CURRENT_BRANCH_CURSOR)
        return name if _valid_branch_name(name) else DEFAULT_BRANCH

    def _known_branches(self, db) -> list[str]:
        names = {DEFAULT_BRANCH}
        for ref_name in self.catalog.list_refs(db, BRANCH_REF_PREFIX):
            name = ref_name.removeprefix(BRANCH_REF_PREFIX)
            if _valid_branch_name(name):
                names.add(name)
        rows = db.execute("SELECT name FROM sync_cursors").fetchall()
        for row in rows:
            cursor_name = row["name"]
            if cursor_name.startswith(_BRANCH_EXISTS_PREFIX):
                name = cursor_name.removeprefix(_BRANCH_EXISTS_PREFIX)
                if _valid_branch_name(name):
                    names.add(name)
        return [DEFAULT_BRANCH, *sorted(names - {DEFAULT_BRANCH})]

    def _branch_head(self, db, name: str) -> str | None:
        ref = self.catalog.ref(db, _branch_ref(name))
        if ref is not None or name != DEFAULT_BRANCH:
            return ref
        rows = db.execute(
            "SELECT digest FROM snapshots WHERE kind = ? ORDER BY created_at DESC, rowid DESC",
            (SNAPSHOT_KIND,),
        ).fetchall()
        for row in rows:
            if self._manifest(row["digest"])["branch"] == DEFAULT_BRANCH:
                return row["digest"]
        return None

    def _branch_entry(self, name: str, head: str | None, current: str) -> dict:
        return {
            "name": name,
            "branch": name,
            "head": head,
            "head_digest": head,
            "snapshot_count": self._walk_count(head),
            "is_current": name == current,
        }

    def _walk_count(self, head: str | None) -> int:
        count = 0
        seen = set()
        digest = head
        while digest is not None and digest not in seen:
            seen.add(digest)
            count += 1
            digest = self._manifest(digest)["parent"]
        return count

    def _load_snapshot(self, db, digest: str) -> dict:
        try:
            valid_digest(digest)
        except InvalidDigest as exc:
            raise SnapshotNotFound(f"Unknown snapshot: {digest!r}") from exc
        kind = self.catalog.snapshot_kind(db, digest)
        if kind != SNAPSHOT_KIND:
            raise SnapshotNotFound(f"Unknown snapshot: {digest}")
        parts = self.catalog.snapshot_parts(db, digest)
        manifest = self._manifest(digest)
        board_parts = {
            name: object_digest for name, object_digest in parts.items() if name != MANIFEST_PART
        }
        if parts.get(MANIFEST_PART) != digest or board_parts != manifest["boards"]:
            raise SnapshotCorrupted(f"Snapshot {digest} parts do not match its manifest")
        return manifest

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
        schema = manifest.get("schema") if isinstance(manifest, dict) else None
        parent = manifest.get("parent") if isinstance(manifest, dict) else None
        branch = manifest.get("branch") if isinstance(manifest, dict) else None
        if schema == SNAPSHOT_SCHEMA:
            branch_ok = _valid_branch_name(branch)
        elif schema == SNAPSHOT_SCHEMA_V1:
            branch_ok = "branch" not in manifest or _valid_branch_name(branch)
        else:
            branch_ok = False
        parent_ok = parent is None
        if isinstance(parent, str):
            try:
                valid_digest(parent)
                parent_ok = True
            except InvalidDigest:
                parent_ok = False
        elif parent is not None:
            parent_ok = False
        if schema == SNAPSHOT_SCHEMA_V1 and "parent" not in manifest:
            parent_ok = True
        if (
            not isinstance(manifest, dict)
            or schema not in (SNAPSHOT_SCHEMA_V1, SNAPSHOT_SCHEMA)
            or type(schema) is not int
            or manifest.get("kind") != SNAPSHOT_KIND
            or not isinstance(manifest.get("created_at"), str)
            or not isinstance(manifest.get("message"), str)
            or not isinstance(manifest.get("actor"), str)
            or not branch_ok
            or not parent_ok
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
        manifest = dict(manifest)
        if schema == SNAPSHOT_SCHEMA_V1:
            manifest.setdefault("branch", DEFAULT_BRANCH)
            manifest.setdefault("parent", None)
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
