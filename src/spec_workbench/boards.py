"""Atomic board editing, comment history and field-level conflict detection.

Pure board logic lives in :mod:`spec_workbench.board_domain`. This module
keeps the SQLite persistence that owns board documents, operation receipts,
and change history, and delegates every reducer to the domain module. The
public names below are re-exported from the domain module so existing imports
keep working with identical types.
"""

import json
import sqlite3
from contextlib import closing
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
    validate_actor,
)

__all__ = [
    "BoardConflict",
    "BoardError",
    "BoardForbidden",
    "BoardInvalid",
    "BoardNotFound",
    "BoardStore",
]

# Private aliases keep the names this module carried before the extraction
# available to anything that reached for them.
_public = public_board
_json = encode_json
_object = require_object
_array = require_array
_identifier = identifier
_choice = choice
_revision = revision_value
_actor = validate_actor
_OPERATIONS = board_domain.OPERATIONS

_SCHEMA = """
CREATE TABLE IF NOT EXISTS board_states (
    id TEXT PRIMARY KEY,
    state TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS one_master_board
    ON board_states (json_extract(state, '$.kind'))
    WHERE json_extract(state, '$.kind') = 'master';
CREATE TABLE IF NOT EXISTS board_changes (
    board_id TEXT NOT NULL REFERENCES board_states(id),
    revision INTEGER NOT NULL,
    operation_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    actor TEXT NOT NULL,
    created_at TEXT NOT NULL,
    target TEXT NOT NULL,
    PRIMARY KEY (board_id, revision),
    UNIQUE (board_id, operation_id)
);
"""


class BoardStore:
    """Owns the board transaction and preserves one authoritative history per board."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db:
            db.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    @staticmethod
    def _load(db: sqlite3.Connection, board_id: str) -> dict:
        row = db.execute("SELECT state FROM board_states WHERE id = ?", (board_id,)).fetchone()
        if row is None:
            raise BoardNotFound(f"No board with ID {board_id!r}")
        return json.loads(row["state"])

    def _insert(self, board: dict, *, importing: bool = False) -> dict:
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if board["kind"] == "master":
                existing = db.execute(
                    "SELECT state FROM board_states WHERE json_extract(state, '$.kind') = 'master'"
                ).fetchone()
                if existing is not None:
                    if not importing:
                        return _public(json.loads(existing["state"]))
                    board["kind"] = "study"
            db.execute(
                "INSERT INTO board_states (id, state) VALUES (?, ?)",
                (board["id"], _json(board)),
            )
        return _public(board)

    def create_board(self, title: str, kind: str = "study") -> dict:
        return self._insert(board_domain.new_board(title, kind))

    def import_board(self, snapshot: dict) -> dict:
        """Copy a snapshot into a new board without inheriting approval or verification."""
        return self._insert(board_domain.import_snapshot(snapshot), importing=True)

    def list_boards(self) -> list[dict]:
        with closing(self._connect()) as db:
            rows = db.execute(
                """SELECT id, json_extract(state, '$.title') AS title,
                     json_extract(state, '$.kind') AS kind,
                     json_extract(state, '$.revision') AS revision
                   FROM board_states
                   ORDER BY kind, title COLLATE NOCASE, id"""
            ).fetchall()
        return [dict(row) for row in rows]

    def get_board(self, board_id: str) -> dict:
        with closing(self._connect()) as db:
            return _public(self._load(db, _identifier(board_id, "board ID")))

    def _apply_locked(self, db, board, actor, operation):
        board_id = board["id"]
        operation = _object(operation, "operation")
        key = _identifier(operation.get("op_id"), "operation ID")
        _kind = _choice(operation.get("kind"), OPERATION_KINDS, "operation kind")
        encoded = _json(operation)
        previous = db.execute(
            "SELECT operation, actor FROM board_changes WHERE board_id = ? AND operation_id = ?",
            (board_id, key),
        ).fetchone()
        if previous is not None:
            if previous["operation"] != encoded or not board_domain.same_actor(
                actor, json.loads(previous["actor"])
            ):
                raise BoardConflict(f"Operation ID {key!r} is already in use", board)
            return board

        timestamp = board_domain.now_timestamp()
        board, target = board_domain.apply_operation(board, actor, operation, timestamp)
        db.execute(
            """INSERT INTO board_changes
               (board_id, revision, operation_id, operation, actor, created_at, target)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (board_id, board["revision"], key, encoded, _json(actor), timestamp, target),
        )
        return board

    def apply(self, board_id: str, actor: dict, operation: dict) -> dict:
        board_id = _identifier(board_id, "board ID")
        actor = _actor(actor)
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            board = self._load(db, board_id)
            board = self._apply_locked(db, board, actor, operation)
            db.execute("UPDATE board_states SET state = ? WHERE id = ?", (_json(board), board_id))
            return _public(board)

    def apply_batch(self, board_id: str, actor: dict, operations: list[dict]) -> dict:
        board_id = _identifier(board_id, "board ID")
        actor = _actor(actor)
        operations = _array(operations, "operations")
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            board = self._load(db, board_id)
            committed = json.loads(_json(board))
            try:
                for operation in operations:
                    board = self._apply_locked(db, board, actor, operation)
            except BoardConflict as exc:
                raise BoardConflict(str(exc), committed) from exc
            db.execute("UPDATE board_states SET state = ? WHERE id = ?", (_json(board), board_id))
            return _public(board)

    @staticmethod
    def _public_changes(rows):
        result = []
        for row in rows:
            change = dict(row)
            change["actor"] = json.loads(change["actor"])
            operation = json.loads(change.pop("operation"))
            change["kind"] = operation["kind"]
            if operation["kind"] == "item_edit":
                change["fields"] = sorted(operation["patch"])
            result.append(change)
        return result

    def history(self, board_id: str, since: int = 0, *, tail=None, limit=None) -> dict:
        board_id = _identifier(board_id, "board ID")
        since = min(_revision(since, "history revision"), (1 << 63) - 1)
        if tail is not None and limit is not None:
            raise BoardInvalid("Choose tail or limit, not both")
        if tail is not None and (type(tail) is not int or not 1 <= tail <= 500):
            raise BoardInvalid("History tail must be between 1 and 500")
        if limit is not None and (type(limit) is not int or not 1 <= limit <= 500):
            raise BoardInvalid("History limit must be between 1 and 500")
        with closing(self._connect()) as db:
            row = db.execute(
                """SELECT json_extract(state, '$.revision') AS revision
                   FROM board_states WHERE id = ?""",
                (board_id,),
            ).fetchone()
            if row is None:
                raise BoardNotFound(f"No board with ID {board_id!r}")
            revision = int(row["revision"])
            columns = """revision, operation_id AS op_id, operation, actor, created_at, target"""
            if tail is not None:
                rows = db.execute(
                    f"""SELECT * FROM (
                          SELECT {columns} FROM board_changes
                          WHERE board_id = ? AND revision > ?
                          ORDER BY revision DESC LIMIT ?
                        ) ORDER BY revision""",
                    (board_id, since, tail),
                ).fetchall()
                has_more = bool(rows) and rows[0]["revision"] > since + 1
            elif limit is not None:
                rows = db.execute(
                    f"""SELECT {columns} FROM board_changes
                        WHERE board_id = ? AND revision > ?
                        ORDER BY revision LIMIT ?""",
                    (board_id, since, limit + 1),
                ).fetchall()
                has_more = len(rows) > limit
                rows = rows[:limit]
            else:
                rows = db.execute(
                    f"""SELECT {columns} FROM board_changes
                        WHERE board_id = ? AND revision > ? ORDER BY revision""",
                    (board_id, since),
                ).fetchall()
                has_more = False
        return {"changes": self._public_changes(rows), "revision": revision, "has_more": has_more}

    def changes(self, board_id: str, since: int) -> list[dict]:
        return self.history(board_id, since)["changes"]
