"""Catalog-backed workspace service for boards.

Boards only. Reviews are out of scope for this unit, so nothing here creates,
reads, or applies review operations even though migrated review objects may
sit beside the board scenes in the same store.

The service holds board documents as immutable scenes in the object store and
indexes them in the catalog, laid out exactly as ``migration.py`` writes a
destination: object files under the store directory and one
``catalog.sqlite3`` beside them. Every write runs inside one catalog
transaction. The operation receipt is checked first, the current scene is
loaded, the pure reducer in :mod:`spec_workbench.board_domain` runs, and only
then are the new scene objects written, the receipt and change recorded, and
the board ref moved. Objects land before the catalog commit, so an interrupted
write leaves collectible orphans rather than a ref pointing at missing bytes.

Public return shapes match ``BoardStore`` output with underscore-private keys
stripped. Field versions, board revisions, retired ids, and receipt replay
behave exactly as the SQLite store behaves, including for boards and changes
that arrived through migration.

Scene revisions are branch-local history lengths. A revision counts the
changes recorded for its board on its own branch, so the same numeric
revision can exist once per branch, and ADR 0001's revision-equals-change-count
invariant reads per branch rather than once per board globally. Operation
receipts stay global per board, so an operation id replays without landing
twice whichever branch recorded it. Scene revisions are never renumbered when
a branch switch or a restore rewinds a board ref.
"""

import json
from pathlib import Path

from . import board_domain
from .board_domain import (
    OPERATION_KINDS,
    BoardConflict,
    BoardError,
    BoardForbidden,
    BoardInvalid,
    BoardNotFound,
    choice,
    encode_json,
    identifier,
    public_board,
    require_array,
    require_object,
    revision_value,
    same_actor,
    validate_actor,
)
from .storage.catalog import Catalog
from .storage.object_store import FilesystemObjectStore
from .storage.scene_store import SceneStore, canonical_json

__all__ = [
    "BoardConflict",
    "BoardError",
    "BoardForbidden",
    "BoardInvalid",
    "BoardNotFound",
    "WorkspaceService",
]

BOARD_OPERATION_SCOPE = "board-op"


def _fingerprint(encoded_operation: str, actor: dict) -> str:
    """Receipt fingerprint over the exact operation bytes and actor identity.

    Role is deliberately excluded, mirroring the SQLite store, where replaying
    an accepted operation still succeeds after the actor role changes.
    """
    return encode_json({"actor": [actor["id"], actor["verified"]], "operation": encoded_operation})


class WorkspaceService:
    """Board CRUD and atomic edits over a catalog plus object store directory."""

    def __init__(self, store_directory: str | Path):
        self.directory = Path(store_directory)
        self.root = self.directory
        self.directory.mkdir(parents=True, exist_ok=True)
        self.objects = FilesystemObjectStore(self.directory)
        self.object_store = self.objects
        self.catalog = Catalog(self.directory / "catalog.sqlite3")
        self.scenes = SceneStore(self.objects, self.catalog)
        self.scene_store = self.scenes

    def _master_board(self, db) -> dict | None:
        for digest in self.catalog.list_refs(db, "board:").values():
            board = self.scenes.load_scene(digest)
            if board.get("kind") == "master":
                return board
        return None

    def _load_board(self, db, board_id: str) -> dict:
        digest = self.catalog.ref(db, SceneStore.ref_name(board_id))
        if digest is None:
            raise BoardNotFound(f"No board with ID {board_id!r}")
        return self.scenes.load_scene(digest)

    def create_board(self, title: str, kind: str = "study") -> dict:
        board = board_domain.new_board(title, kind)
        with self.catalog.transaction() as db:
            if board["kind"] == "master":
                existing = self._master_board(db)
                if existing is not None:
                    return public_board(existing)
            self.scenes.write_scene(board, db=db)
        return public_board(board)

    def import_board(self, snapshot: dict) -> dict:
        """Import a board snapshot, demoting a duplicate master to study.

        Accepts a public board dict as ``BoardStore.import_board`` does, and
        also the ``{"schema": 1, "board": ...}`` workspace export envelope.
        """
        if isinstance(snapshot, dict) and isinstance(snapshot.get("board"), dict):
            snapshot = snapshot["board"]
        board = board_domain.import_snapshot(snapshot)
        with self.catalog.transaction() as db:
            if board["kind"] == "master" and self._master_board(db) is not None:
                board["kind"] = "study"
            self.scenes.write_scene(board, db=db)
        return public_board(board)

    def get_board(self, board_id: str) -> dict:
        board_id = identifier(board_id, "board ID")
        with self.catalog.read() as db:
            return public_board(self._load_board(db, board_id))

    def export_board(self, board_id: str) -> dict:
        """Return the public board document, ready to pass to ``import_board``."""
        return self.get_board(board_id)

    def list_boards(self) -> list[dict]:
        with self.catalog.read() as db:
            boards = [
                self.scenes.load_scene(digest)
                for digest in self.catalog.list_refs(db, "board:").values()
            ]

        def sort_key(board):
            title = board.get("title", "")
            lowered = "".join(chr(ord(char) + 32) if "A" <= char <= "Z" else char for char in title)
            return (board.get("kind", ""), lowered, board.get("id", ""))

        return [
            {
                "id": board["id"],
                "title": board["title"],
                "kind": board["kind"],
                "revision": board["revision"],
            }
            for board in sorted(boards, key=sort_key)
        ]

    def _receipt_replay(self, db, board: dict, actor: dict, key: str, encoded: str) -> bool:
        """Return True when this exact operation already landed for this actor."""
        board_id = board["id"]
        receipt = self.catalog.receipt(db, BOARD_OPERATION_SCOPE, board_id, key)
        if receipt is not None:
            if receipt["fingerprint"] != _fingerprint(encoded, actor):
                raise BoardConflict(f"Operation ID {key!r} is already in use", board)
            return True
        # Boards that arrived through migration carry their receipts as change
        # history rather than receipt rows, so fall back to the change record.
        row = db.execute(
            "SELECT actor, object FROM changes WHERE board_id = ? AND op_id = ?",
            (board_id, key),
        ).fetchone()
        if row is None:
            return False
        record = json.loads(self.objects.get(row["object"]))
        if record.get("operation") != encoded or not same_actor(actor, json.loads(record["actor"])):
            raise BoardConflict(f"Operation ID {key!r} is already in use", board)
        return True

    def _apply_locked(self, db, board, actor, operation):
        board_id = board["id"]
        operation = require_object(operation, "operation")
        key = identifier(operation.get("op_id"), "operation ID")
        _kind = choice(operation.get("kind"), OPERATION_KINDS, "operation kind")
        encoded = encode_json(operation)
        if self._receipt_replay(db, board, actor, key, encoded):
            return board

        timestamp = board_domain.now_timestamp()
        board, target = board_domain.apply_operation(board, actor, operation, timestamp)
        self.scenes.write_scene(board, db=db)
        self.catalog.record_receipt(
            db,
            BOARD_OPERATION_SCOPE,
            board_id,
            key,
            _fingerprint(encoded, actor),
            str(board["revision"]),
        )
        record = {
            "board_id": board_id,
            "revision": board["revision"],
            "operation_id": key,
            "operation": encoded,
            "actor": encode_json(actor),
            "created_at": timestamp,
            "target": target,
        }
        data = canonical_json(record)
        change_digest = self.objects.put_if_absent(data)
        self.catalog.record_object(db, change_digest, len(data))
        self.catalog.record_change(
            db,
            board_id,
            board["revision"],
            key,
            encode_json(actor),
            timestamp,
            target,
            change_digest,
            branch=self.catalog.current_branch(db),
        )
        return board

    def apply(self, board_id: str, actor: dict, operation: dict) -> dict:
        board_id = identifier(board_id, "board ID")
        actor = validate_actor(actor)
        with self.catalog.transaction() as db:
            board = self._load_board(db, board_id)
            board = self._apply_locked(db, board, actor, operation)
            return public_board(board)

    def apply_batch(self, board_id: str, actor: dict, operations: list[dict]) -> dict:
        board_id = identifier(board_id, "board ID")
        actor = validate_actor(actor)
        operations = require_array(operations, "operations")
        with self.catalog.transaction() as db:
            board = self._load_board(db, board_id)
            committed = json.loads(encode_json(board))
            try:
                for operation in operations:
                    board = self._apply_locked(db, board, actor, operation)
            except BoardConflict as exc:
                raise BoardConflict(str(exc), committed) from exc
            return public_board(board)

    def _public_change(self, row) -> dict:
        record = json.loads(self.objects.get(row["object"]))
        operation = json.loads(record["operation"])
        change = {
            "revision": row["revision"],
            "op_id": row["op_id"],
            "actor": json.loads(record["actor"]),
            "created_at": row["created_at"],
            "target": row["target"],
            "kind": operation["kind"],
        }
        if operation["kind"] == "item_edit":
            change["fields"] = sorted(operation["patch"])
        return change

    def history(
        self, board_id: str, since: int = 0, tail=None, limit=None, branch: str | None = None
    ) -> dict:
        board_id = identifier(board_id, "board ID")
        since = min(revision_value(since, "history revision"), (1 << 63) - 1)
        if branch is not None:
            branch = identifier(branch, "branch")
        if tail is not None and limit is not None:
            raise BoardInvalid("Choose tail or limit, not both")
        if tail is not None and (type(tail) is not int or not 1 <= tail <= 500):
            raise BoardInvalid("History tail must be between 1 and 500")
        if limit is not None and (type(limit) is not int or not 1 <= limit <= 500):
            raise BoardInvalid("History limit must be between 1 and 500")
        with self.catalog.read() as db:
            board = self._load_board(db, board_id)
            revision = int(board["revision"])
            resolved_branch = branch if branch is not None else self.catalog.current_branch(db)
            columns = "seq, revision, op_id, actor, created_at, target, object"
            if tail is not None:
                total = db.execute(
                    "SELECT COUNT(*) FROM changes"
                    " WHERE board_id = ? AND branch = ? AND revision > ?",
                    (board_id, resolved_branch, since),
                ).fetchone()[0]
                rows = db.execute(
                    f"""SELECT * FROM (
                          SELECT {columns} FROM changes
                          WHERE board_id = ? AND branch = ? AND revision > ?
                          ORDER BY seq DESC LIMIT ?
                        ) ORDER BY seq""",
                    (board_id, resolved_branch, since, tail),
                ).fetchall()
                has_more = total > len(rows)
            elif limit is not None:
                rows = db.execute(
                    f"""SELECT {columns} FROM changes
                        WHERE board_id = ? AND branch = ? AND revision > ?
                        ORDER BY seq LIMIT ?""",
                    (board_id, resolved_branch, since, limit + 1),
                ).fetchall()
                has_more = len(rows) > limit
                rows = rows[:limit]
            else:
                rows = db.execute(
                    f"""SELECT {columns} FROM changes
                        WHERE board_id = ? AND branch = ? AND revision > ? ORDER BY seq""",
                    (board_id, resolved_branch, since),
                ).fetchall()
                has_more = False
            changes = [self._public_change(dict(row)) for row in rows]
        return {"changes": changes, "revision": revision, "has_more": has_more}

    def changes(self, board_id: str, since: int, branch: str | None = None) -> list[dict]:
        return self.history(board_id, since, branch=branch)["changes"]
