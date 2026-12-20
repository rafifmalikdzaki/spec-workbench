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

import copy
import json
from datetime import UTC, datetime
from pathlib import Path

from .board_domain import DEFAULT_FIELDS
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


class MergeError(VersioningError):
    """A branch merge could not run."""


class MergeBranchNotFound(MergeError, BranchNotFound):
    """The branch named for a merge does not exist."""


class MergeConflict(MergeError):
    """A three-way merge found conflicts and wrote nothing."""

    def __init__(self, message: str, conflicts: list[dict]):
        super().__init__(message)
        self.conflicts = conflicts
        self.conflict_list = conflicts


_MISSING = object()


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

    def merge_branch(self, name: str, actor_id: str, message: str | None = None) -> dict:
        _validate_branch_name(name)
        if not isinstance(actor_id, str) or not actor_id.strip():
            raise MergeError("A merge needs an actor")
        if message is not None and (not isinstance(message, str) or not message.strip()):
            raise MergeError("A merge message must not be empty")
        with self.catalog.read() as db:
            current = self._current_branch(db)
            if name not in self._known_branches(db):
                raise MergeBranchNotFound(f"Unknown branch: {name!r}")
            ours_head = self._branch_head(db, current)
            theirs_head = self._branch_head(db, name)
            ours_manifest = (
                {} if ours_head is None else dict(self._load_snapshot(db, ours_head)["boards"])
            )
            theirs_manifest = (
                {} if theirs_head is None else dict(self._load_snapshot(db, theirs_head)["boards"])
            )
            live_boards = {
                ref_name.removeprefix("board:"): digest
                for ref_name, digest in self.catalog.list_refs(db, "board:").items()
            }
        if name == current:
            raise MergeError(f"Cannot merge branch {name!r} into itself")
        if theirs_head is None and ours_head is None:
            return {
                "fast_forward": True,
                "branch": name,
                "source": name,
                "source_branch": name,
                "current_branch": current,
                "target_branch": current,
                "head": None,
                "digest": None,
                "snapshot": None,
                "snapshot_digest": None,
                "boards": [],
                "board_ids": [],
                "merged_board_ids": [],
                "merged_boards": [],
                "board_digests": {},
            }
        if theirs_head is None:
            raise MergeError(f"Branch {name!r} has no snapshot to merge")
        ours_ancestors = self._ancestors(ours_head)
        theirs_ancestors = self._ancestors(theirs_head)
        if ours_head is None or ours_head in theirs_ancestors:
            with self.catalog.transaction() as db:
                for board_id in sorted(set(ours_manifest) - set(theirs_manifest)):
                    db.execute("DELETE FROM refs WHERE name = ?", (SceneStore.ref_name(board_id),))
                for board_id, digest in sorted(theirs_manifest.items()):
                    self.catalog.set_ref(db, SceneStore.ref_name(board_id), digest)
                self.catalog.set_ref(db, _branch_ref(current), theirs_head)
                self.catalog.set_ref(db, LATEST_REF, theirs_head)
            merged_ids = sorted(theirs_manifest)
            return {
                "fast_forward": True,
                "branch": name,
                "source": name,
                "source_branch": name,
                "current_branch": current,
                "target_branch": current,
                "head": theirs_head,
                "digest": theirs_head,
                "snapshot": theirs_head,
                "snapshot_digest": theirs_head,
                "boards": merged_ids,
                "board_ids": merged_ids,
                "merged_board_ids": merged_ids,
                "merged_boards": merged_ids,
                "board_digests": dict(theirs_manifest),
            }
        ours_ancestor_set = set(ours_ancestors)
        lca = next((digest for digest in theirs_ancestors if digest in ours_ancestor_set), None)
        if lca is None:
            raise MergeError(f"Branches {current!r} and {name!r} have no common ancestor")
        with self.catalog.read() as db:
            base_manifest = dict(self._load_snapshot(db, lca)["boards"])
        ours_map = dict(ours_manifest)
        ours_map.update(live_boards)
        conflicts: list[dict] = []
        final_digests: dict[str, str | None] = {}
        merged_scenes: dict[str, dict] = {}
        for board_id in sorted(set(base_manifest) | set(ours_map) | set(theirs_manifest)):
            base_digest = base_manifest.get(board_id)
            ours_digest = ours_map.get(board_id)
            theirs_digest = theirs_manifest.get(board_id)
            if ours_digest == theirs_digest:
                final_digests[board_id] = ours_digest
            elif ours_digest == base_digest:
                final_digests[board_id] = theirs_digest
            elif theirs_digest == base_digest:
                final_digests[board_id] = ours_digest
            elif base_digest is not None and (ours_digest is None or theirs_digest is None):
                conflicts.append(
                    {
                        "board": board_id,
                        "field": "delete-vs-edit",
                        "ours": None
                        if ours_digest is None
                        else copy.deepcopy(self.scenes.load_scene(ours_digest)),
                        "theirs": None
                        if theirs_digest is None
                        else copy.deepcopy(self.scenes.load_scene(theirs_digest)),
                    }
                )
                final_digests[board_id] = ours_digest
            else:
                ours_board = self.scenes.load_scene(ours_digest)
                theirs_board = self.scenes.load_scene(theirs_digest)
                if base_digest is None:
                    base_board = {
                        "id": board_id,
                        "title": _MISSING,
                        "kind": _MISSING,
                        "revision": 0,
                        "items": [],
                        "links": [],
                        "threads": [],
                        "_retired_items": [],
                        "_retired_links": [],
                    }
                else:
                    base_board = self.scenes.load_scene(base_digest)
                merged_scenes[board_id] = self._merge_board_dicts(
                    base_board, ours_board, theirs_board, board_id, conflicts
                )
        if conflicts:
            raise MergeConflict(
                f"Merge of {name!r} into {current!r} has {len(conflicts)} conflict(s)", conflicts
            )
        final_digests_all = dict(final_digests)
        with self.catalog.transaction() as db:
            for board_id in sorted(merged_scenes):
                digest = self.scenes.write_scene(merged_scenes[board_id], db=db)
                final_digests_all[board_id] = digest
            for board_id in sorted(final_digests_all):
                digest = final_digests_all[board_id]
                if digest is None:
                    db.execute("DELETE FROM refs WHERE name = ?", (SceneStore.ref_name(board_id),))
                else:
                    self.catalog.set_ref(db, SceneStore.ref_name(board_id), digest)
        snapshot_result = self.snapshot(
            message if message is not None else f"Merge branch {name}", actor_id
        )
        merged_ids = sorted(
            board_id for board_id, digest in final_digests_all.items() if digest is not None
        )
        return {
            "fast_forward": False,
            "branch": name,
            "source": name,
            "source_branch": name,
            "current_branch": current,
            "target_branch": current,
            "head": snapshot_result["digest"],
            "digest": snapshot_result["digest"],
            "snapshot": snapshot_result["digest"],
            "snapshot_digest": snapshot_result["digest"],
            "snapshot_info": snapshot_result,
            "parent": ours_head,
            "boards": merged_ids,
            "board_ids": merged_ids,
            "merged_board_ids": merged_ids,
            "merged_boards": merged_ids,
            "board_digests": {
                board_id: digest
                for board_id, digest in final_digests_all.items()
                if digest is not None
            },
        }

    def _ancestors(self, head: str | None) -> list[str]:
        ancestors = []
        seen = set()
        digest = head
        while digest is not None and digest not in seen:
            seen.add(digest)
            ancestors.append(digest)
            digest = self._manifest(digest)["parent"]
        return ancestors

    def _merge_board_dicts(self, base, ours, theirs, board_id, conflicts):
        merged = copy.deepcopy(ours)
        merged["id"] = board_id
        merged["title"] = self._scalar_merge(
            base.get("title", _MISSING),
            ours.get("title", _MISSING),
            theirs.get("title", _MISSING),
            board_id,
            conflicts,
            field="title",
        )
        merged["kind"] = self._scalar_merge(
            base.get("kind", _MISSING),
            ours.get("kind", _MISSING),
            theirs.get("kind", _MISSING),
            board_id,
            conflicts,
            field="kind",
        )
        merged["revision"] = max(int(ours.get("revision", 0)), int(theirs.get("revision", 0))) + 1
        merged["items"] = self._merge_items(base, ours, theirs, board_id, conflicts)
        merged["links"] = self._merge_links(base, ours, theirs, board_id, conflicts)
        merged["threads"] = self._merge_threads(base, ours, theirs, board_id, conflicts)
        live_item_ids = {item["id"] for item in merged["items"]}
        live_link_ids = {link["id"] for link in merged["links"]}
        merged["_retired_items"] = self._merged_retired(
            base,
            ours,
            theirs,
            "_retired_items",
            live_item_ids,
            {item["id"] for item in base.get("items", [])},
            board_id,
            conflicts,
        )
        merged["_retired_links"] = self._merged_retired(
            base,
            ours,
            theirs,
            "_retired_links",
            live_link_ids,
            {link["id"] for link in base.get("links", [])},
            board_id,
            conflicts,
        )
        return merged

    @staticmethod
    def _scalar_merge(
        base_value, ours_value, theirs_value, board_id, conflicts, *, item=None, field
    ):
        if ours_value == theirs_value:
            chosen = ours_value
        elif ours_value == base_value:
            chosen = theirs_value
        elif theirs_value == base_value:
            chosen = ours_value
        else:
            conflict = {
                "board": board_id,
                "field": field,
                "ours": copy.deepcopy(ours_value),
                "theirs": copy.deepcopy(theirs_value),
            }
            if item is not None:
                conflict = {
                    "board": board_id,
                    "item": item,
                    "field": field,
                    "ours": copy.deepcopy(ours_value),
                    "theirs": copy.deepcopy(theirs_value),
                }
            conflicts.append(conflict)
            chosen = ours_value
        return None if chosen is _MISSING else copy.deepcopy(chosen)

    @staticmethod
    def _ordered_ids(base_list, ours_list, theirs_list):
        seen = []
        for values in (base_list, ours_list, theirs_list):
            for entry in values:
                entry_id = entry["id"]
                if entry_id not in seen:
                    seen.append(entry_id)
        return seen

    def _merge_items(self, base, ours, theirs, board_id, conflicts):
        base_map = {item["id"]: item for item in base.get("items", [])}
        ours_map = {item["id"]: item for item in ours.get("items", [])}
        theirs_map = {item["id"]: item for item in theirs.get("items", [])}
        fields = list(DEFAULT_FIELDS)
        merged = []
        for item_id in self._ordered_ids(
            base.get("items", []), ours.get("items", []), theirs.get("items", [])
        ):
            base_item = base_map.get(item_id)
            ours_item = ours_map.get(item_id)
            theirs_item = theirs_map.get(item_id)
            if ours_item is not None and theirs_item is not None:
                merged_item = {"id": item_id}
                for field in fields:
                    base_value = _MISSING if base_item is None else base_item.get(field, _MISSING)
                    value = self._scalar_merge(
                        base_value,
                        ours_item.get(field, _MISSING),
                        theirs_item.get(field, _MISSING),
                        board_id,
                        conflicts,
                        item=item_id,
                        field=field,
                    )
                    merged_item[field] = value
                merged_item["versions"] = {
                    field: max(
                        int((ours_item.get("versions") or {}).get(field, 0)),
                        int((theirs_item.get("versions") or {}).get(field, 0)),
                    )
                    for field in fields
                }
                merged.append(merged_item)
            elif ours_item is not None and base_item is not None:
                if any(ours_item.get(field) != base_item.get(field) for field in fields):
                    conflicts.append(
                        {
                            "board": board_id,
                            "item": item_id,
                            "field": "delete-vs-edit",
                            "ours": copy.deepcopy(ours_item),
                            "theirs": None,
                        }
                    )
            elif theirs_item is not None and base_item is not None:
                if any(theirs_item.get(field) != base_item.get(field) for field in fields):
                    conflicts.append(
                        {
                            "board": board_id,
                            "item": item_id,
                            "field": "delete-vs-edit",
                            "ours": None,
                            "theirs": copy.deepcopy(theirs_item),
                        }
                    )
            elif ours_item is not None:
                merged.append(copy.deepcopy(ours_item))
            elif theirs_item is not None:
                merged.append(copy.deepcopy(theirs_item))
        return merged

    def _merge_links(self, base, ours, theirs, board_id, conflicts):
        base_map = {link["id"]: link for link in base.get("links", [])}
        ours_map = {link["id"]: link for link in ours.get("links", [])}
        theirs_map = {link["id"]: link for link in theirs.get("links", [])}
        merged = []
        for link_id in self._ordered_ids(
            base.get("links", []), ours.get("links", []), theirs.get("links", [])
        ):
            base_link = base_map.get(link_id)
            ours_link = ours_map.get(link_id)
            theirs_link = theirs_map.get(link_id)
            if ours_link is not None and theirs_link is not None:
                if ours_link == theirs_link:
                    merged.append(copy.deepcopy(ours_link))
                elif base_link is not None and ours_link == base_link:
                    merged.append(copy.deepcopy(theirs_link))
                elif base_link is not None and theirs_link == base_link:
                    merged.append(copy.deepcopy(ours_link))
                else:
                    conflicts.append(
                        {
                            "board": board_id,
                            "item": link_id,
                            "field": "link",
                            "ours": copy.deepcopy(ours_link),
                            "theirs": copy.deepcopy(theirs_link),
                        }
                    )
                    merged.append(copy.deepcopy(ours_link))
            elif ours_link is not None and base_link is not None:
                if ours_link != base_link:
                    conflicts.append(
                        {
                            "board": board_id,
                            "item": link_id,
                            "field": "delete-vs-edit",
                            "ours": copy.deepcopy(ours_link),
                            "theirs": None,
                        }
                    )
            elif theirs_link is not None and base_link is not None:
                if theirs_link != base_link:
                    conflicts.append(
                        {
                            "board": board_id,
                            "item": link_id,
                            "field": "delete-vs-edit",
                            "ours": None,
                            "theirs": copy.deepcopy(theirs_link),
                        }
                    )
            elif ours_link is not None:
                merged.append(copy.deepcopy(ours_link))
            elif theirs_link is not None:
                merged.append(copy.deepcopy(theirs_link))
        return merged

    def _merge_threads(self, base, ours, theirs, board_id, conflicts):
        base_map = {thread["id"]: thread for thread in base.get("threads", [])}
        ours_map = {thread["id"]: thread for thread in ours.get("threads", [])}
        theirs_map = {thread["id"]: thread for thread in theirs.get("threads", [])}
        merged = []
        for thread_id in self._ordered_ids(
            base.get("threads", []), ours.get("threads", []), theirs.get("threads", [])
        ):
            base_thread = base_map.get(thread_id)
            ours_thread = ours_map.get(thread_id)
            theirs_thread = theirs_map.get(thread_id)
            if ours_thread is not None and theirs_thread is not None:
                merged_thread = {
                    "id": thread_id,
                    "item_id": self._scalar_merge(
                        _MISSING if base_thread is None else base_thread.get("item_id", _MISSING),
                        ours_thread.get("item_id", _MISSING),
                        theirs_thread.get("item_id", _MISSING),
                        board_id,
                        conflicts,
                        item=thread_id,
                        field="item_id",
                    ),
                    "resolved": self._scalar_merge(
                        _MISSING if base_thread is None else base_thread.get("resolved", _MISSING),
                        ours_thread.get("resolved", _MISSING),
                        theirs_thread.get("resolved", _MISSING),
                        board_id,
                        conflicts,
                        item=thread_id,
                        field="resolved",
                    ),
                    "comments": self._merge_comments(
                        base_thread, ours_thread, theirs_thread, board_id, thread_id, conflicts
                    ),
                }
                merged.append(merged_thread)
            elif ours_thread is not None and base_thread is not None:
                if ours_thread != base_thread:
                    conflicts.append(
                        {
                            "board": board_id,
                            "item": thread_id,
                            "field": "delete-vs-edit",
                            "ours": copy.deepcopy(ours_thread),
                            "theirs": None,
                        }
                    )
            elif theirs_thread is not None and base_thread is not None:
                if theirs_thread != base_thread:
                    conflicts.append(
                        {
                            "board": board_id,
                            "item": thread_id,
                            "field": "delete-vs-edit",
                            "ours": None,
                            "theirs": copy.deepcopy(theirs_thread),
                        }
                    )
            elif ours_thread is not None:
                merged.append(copy.deepcopy(ours_thread))
            elif theirs_thread is not None:
                merged.append(copy.deepcopy(theirs_thread))
        return merged

    def _merge_comments(
        self, base_thread, ours_thread, theirs_thread, board_id, thread_id, conflicts
    ):
        maps = []
        for thread in (base_thread, ours_thread, theirs_thread):
            comments = {} if thread is None else {c["id"]: c for c in thread.get("comments", [])}
            maps.append(comments)
        base_map, ours_map, theirs_map = maps
        comment_ids = []
        for mapping in maps:
            for comment_id in mapping:
                if comment_id not in comment_ids:
                    comment_ids.append(comment_id)
        merged = []
        for comment_id in comment_ids:
            present = [mapping[comment_id] for mapping in maps if comment_id in mapping]
            bodies = {comment.get("body") for comment in present}
            if len(bodies) > 1:
                ours_comment = ours_map.get(comment_id, base_map.get(comment_id))
                theirs_comment = theirs_map.get(comment_id, base_map.get(comment_id))
                conflicts.append(
                    {
                        "board": board_id,
                        "item": thread_id,
                        "field": f"comment:{comment_id}",
                        "ours": copy.deepcopy(ours_comment),
                        "theirs": copy.deepcopy(theirs_comment),
                    }
                )
            chosen = ours_map.get(comment_id)
            if chosen is None:
                chosen = theirs_map.get(comment_id)
            if chosen is None:
                chosen = base_map.get(comment_id)
            merged.append(copy.deepcopy(chosen))
        merged.sort(key=lambda comment: (comment.get("created_at") or "", comment.get("id") or ""))
        return merged

    @staticmethod
    def _merged_retired(base, ours, theirs, key, live_ids, base_entity_ids, board_id, conflicts):
        union = []
        for source in (ours, theirs, base):
            for entry_id in source.get(key, []) or []:
                if entry_id not in union:
                    union.append(entry_id)
        for entry_id in sorted(base_entity_ids - live_ids):
            if entry_id not in union:
                union.append(entry_id)
        for entry_id in sorted(set(union) & set(live_ids)):
            conflicts.append(
                {
                    "board": board_id,
                    "item": entry_id,
                    "field": key,
                    "ours": copy.deepcopy(ours.get(key, [])),
                    "theirs": copy.deepcopy(theirs.get(key, [])),
                }
            )
        return [entry_id for entry_id in union if entry_id not in live_ids]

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
