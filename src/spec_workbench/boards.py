"""Atomic board editing, comment history and field-level conflict detection."""

import json
import math
import sqlite3
from collections.abc import Callable, Collection
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from .identifiers import IdentifierError, validate_identifier

_KINDS = {"study", "master"}
_ITEM_KINDS = {"note", "card", "mermaid", "frame", "link"}
_DEFAULT_FIELDS = {
    "kind": "note",
    "title": "",
    "text": "",
    "x": 0,
    "y": 0,
    "width": 260,
    "height": 160,
    "ref": None,
}
_ROLES = {"admin", "editor", "member"}
_COMMENT_OPERATIONS = {"thread_add", "thread_reply", "thread_resolve"}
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


class BoardError(ValueError):
    """Board validation or application failed."""


class BoardInvalid(BoardError):
    """The supplied operation or board is malformed."""


class BoardNotFound(BoardError):
    """The requested board or board entity does not exist."""


class BoardForbidden(BoardError):
    """The actor cannot perform the requested operation."""


class BoardConflict(BoardError):
    """The operation conflicts with a newer edit or an existing identifier."""

    def __init__(self, message: str, current: dict):
        super().__init__(message)
        self.current = _public(current)


def _public(board: dict) -> dict:
    return {key: value for key, value in board.items() if not key.startswith("_")}


def _json(value) -> str:
    try:
        return json.dumps(value, ensure_ascii=True, allow_nan=False, sort_keys=True)
    except (TypeError, ValueError, RecursionError) as exc:
        raise BoardInvalid("Expected JSON-compatible board data") from exc


def _object(value, label: str) -> dict:
    if not isinstance(value, dict):
        raise BoardInvalid(f"Expected {label} object")
    return value


def _array(value, label: str) -> list:
    if not isinstance(value, list):
        raise BoardInvalid(f"Expected {label} array")
    return value


def _identifier(value, label: str) -> str:
    try:
        return validate_identifier(value, label)
    except IdentifierError as exc:
        raise BoardInvalid(str(exc)) from exc


def _choice(value, choices: Collection[str], label: str) -> str:
    if not isinstance(value, str) or value not in choices:
        raise BoardInvalid(f"Invalid {label}")
    return value


def _string(value, label: str, *, limit: int = 100_000, required: bool = False) -> str:
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise BoardInvalid(f"Invalid {label}")
    return value


def _revision(value, label: str) -> int:
    if type(value) is not int or value < 0:
        raise BoardInvalid(f"Invalid {label}")
    return value


def _actor(value) -> dict:
    value = _object(value, "actor")
    if type(value.get("verified")) is not bool:
        raise BoardInvalid("Expected actor verification state")
    return {
        "id": _string(value.get("id"), "actor identity", limit=240, required=True),
        "role": _choice(value.get("role"), _ROLES, "actor role"),
        "verified": value["verified"],
    }


def _timestamp() -> str:
    return datetime.now(UTC).isoformat()


def _lookup(board: dict, collection: str, key: str) -> dict:
    for entity in board[collection]:
        if entity["id"] == key:
            return entity
    raise BoardNotFound(f"No {collection[:-1]} with ID {key!r}")


def _reserve(board: dict, collection: str, key: str) -> None:
    if key in board.get(f"_retired_{collection}", []) or any(
        entity["id"] == key for entity in board[collection]
    ):
        raise BoardConflict(f"ID {key!r} has already been used in {collection}", board)


def _board_cas(board: dict, operation: dict) -> None:
    expected = _revision(operation.get("expected_revision"), "expected board revision")
    if expected != board["revision"]:
        raise BoardConflict("The board changed after this operation was prepared", board)


def _field(key: str, value):
    if key == "kind":
        return _choice(value, _ITEM_KINDS, "item kind")
    if key in {"title", "text"}:
        return _string(value, key, limit=240 if key == "title" else 100_000)
    if key == "ref":
        return None if value is None else _string(value, "item reference", limit=500)
    # Bounding the numeric wire format prevents integer or floating point overflow
    # when either the browser or SQLite deserializes untrusted state.
    if type(value) not in (float, int) or abs(value) > 1e12 or not math.isfinite(value):
        raise BoardInvalid(f"Invalid item {key}")
    if key in {"width", "height"} and value <= 0:
        raise BoardInvalid(f"Item {key} must be positive")
    return value


def _normalized_item(item: dict, item_id: str, revision: int) -> dict:
    return {
        "id": item_id,
        **{key: _field(key, item.get(key, default)) for key, default in _DEFAULT_FIELDS.items()},
        "versions": dict.fromkeys(_DEFAULT_FIELDS, revision),
    }


def _item_add(board, operation, actor, timestamp):
    item = _object(operation.get("item"), "item")
    key = _identifier(item.get("id"), "item ID")
    _reserve(board, "items", key)
    board["items"].append(_normalized_item(item, key, board["revision"] + 1))
    return key


def _item_edit(board, operation, actor, timestamp):
    key = _identifier(operation.get("item_id"), "item ID")
    item = _lookup(board, "items", key)
    patch = _object(operation.get("patch"), "item patch")
    expected = _object(operation.get("expected"), "expected versions")
    if not patch or set(patch) - _DEFAULT_FIELDS.keys() or set(patch) != set(expected):
        raise BoardInvalid("Provide exactly one expected version for each patched item field")
    for field, version in expected.items():
        if _revision(version, f"expected {field} version") != item["versions"][field]:
            raise BoardConflict(f"Item field {field!r} was changed by another edit", board)
    for field, value in patch.items():
        item[field] = _field(field, value)
        item["versions"][field] = board["revision"] + 1
    return key


def _item_remove(board, operation, actor, timestamp):
    _board_cas(board, operation)
    key = _identifier(operation.get("item_id"), "item ID")
    board["items"].remove(_lookup(board, "items", key))
    board["_retired_items"].append(key)
    for link in board["links"][:]:
        if key in (link["from"], link["to"]):
            board["links"].remove(link)
            board["_retired_links"].append(link["id"])
    return key


def _link_add(board, operation, actor, timestamp):
    link = _object(operation.get("link"), "link")
    key = _identifier(link.get("id"), "link ID")
    _reserve(board, "links", key)
    source = _identifier(link.get("from"), "source item ID")
    target = _identifier(link.get("to"), "target item ID")
    _lookup(board, "items", source)
    _lookup(board, "items", target)
    board["links"].append(
        {"id": key, "from": source, "to": target, "label": _string(link.get("label", ""), "label")}
    )
    return key


def _link_remove(board, operation, actor, timestamp):
    key = _identifier(operation.get("link_id"), "link ID")
    board["links"].remove(_lookup(board, "links", key))
    board["_retired_links"].append(key)
    return key


def _comment(key: str, body, actor: dict, timestamp: str) -> dict:
    return {
        "id": key,
        "body": _string(body, "comment", required=True),
        "actor": actor,
        "created_at": timestamp,
    }


def _thread_add(board, operation, actor, timestamp):
    key = _identifier(operation.get("thread_id"), "thread ID")
    item = _identifier(operation.get("item_id"), "item ID")
    _reserve(board, "threads", key)
    _lookup(board, "items", item)
    board["threads"].append(
        {
            "id": key,
            "item_id": item,
            "resolved": False,
            "comments": [_comment(key, operation.get("body"), actor, timestamp)],
        }
    )
    return key


def _thread_reply(board, operation, actor, timestamp):
    key = _identifier(operation.get("thread_id"), "thread ID")
    thread = _lookup(board, "threads", key)
    comment = _identifier(operation.get("comment_id"), "comment ID")
    if any(record["id"] == comment for record in thread["comments"]):
        raise BoardConflict(f"Comment ID {comment!r} has already been used in this thread", board)
    thread["comments"].append(_comment(comment, operation.get("body"), actor, timestamp))
    return key


def _same_actor(first: dict, second: dict) -> bool:
    return (first["id"], first["verified"]) == (second["id"], second["verified"])


def _thread_resolve(board, operation, actor, timestamp):
    key = _identifier(operation.get("thread_id"), "thread ID")
    thread = _lookup(board, "threads", key)
    if actor["role"] == "member" and not _same_actor(actor, thread["comments"][0]["actor"]):
        raise BoardForbidden("Only the thread author or a board editor can change its resolution")
    if type(operation.get("resolved")) is not bool:
        raise BoardInvalid("Expected thread resolution state")
    thread["resolved"] = operation["resolved"]
    return key


def _board_rename(board, operation, actor, timestamp):
    _board_cas(board, operation)
    board["title"] = _string(operation.get("title"), "board title", limit=240, required=True)
    return board["id"]


_OPERATIONS: dict[str, Callable[[dict, dict, dict, str], str]] = {
    "item_add": _item_add,
    "item_edit": _item_edit,
    "item_remove": _item_remove,
    "link_add": _link_add,
    "link_remove": _link_remove,
    "thread_add": _thread_add,
    "thread_reply": _thread_reply,
    "thread_resolve": _thread_resolve,
    "board_rename": _board_rename,
}


def _new_board(title: str, kind: str) -> dict:
    return {
        "id": uuid4().hex,
        "title": _string(title, "board title", limit=240, required=True),
        "kind": _choice(kind, _KINDS, "board kind"),
        "revision": 0,
        "items": [],
        "links": [],
        "threads": [],
        "_retired_items": [],
        "_retired_links": [],
    }


def _import_thread(board: dict, thread: dict) -> None:
    thread = _object(thread, "thread")
    key = _identifier(thread.get("id"), "thread ID")
    item = _identifier(thread.get("item_id"), "item ID")
    _reserve(board, "threads", key)
    if not any(record["id"] == item for record in board["items"]):
        if item not in board["_retired_items"]:
            board["_retired_items"].append(item)
    resolved = thread.get("resolved")
    comments = _array(thread.get("comments"), "comments")
    if type(resolved) is not bool or not comments:
        raise BoardInvalid("A comment thread requires comments and a resolution state")
    imported = []
    for record in comments:
        comment = _object(record, "comment")
        comment_id = _identifier(comment.get("id"), "comment ID")
        if any(existing["id"] == comment_id for existing in imported):
            raise BoardInvalid(f"Duplicate imported comment ID {comment_id!r}")
        actor = _actor(comment.get("actor"))
        actor["verified"] = False
        timestamp = _string(comment.get("created_at"), "comment timestamp", limit=50, required=True)
        try:
            datetime.fromisoformat(timestamp)
        except ValueError as exc:
            raise BoardInvalid("Invalid comment timestamp") from exc
        imported.append(_comment(comment_id, comment.get("body"), actor, timestamp))
    board["threads"].append(
        {"id": key, "item_id": item, "resolved": resolved, "comments": imported}
    )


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
        return self._insert(_new_board(title, kind))

    def import_board(self, snapshot: dict) -> dict:
        """Copy a snapshot into a new board without inheriting approval or verification."""
        snapshot = _object(snapshot, "board")
        old_id = _identifier(snapshot.get("id"), "source board ID")
        board = _new_board(snapshot.get("title"), snapshot.get("kind"))
        for value in _array(snapshot.get("items"), "items"):
            item = _object(value, "item")
            key = _identifier(item.get("id"), "item ID")
            _reserve(board, "items", key)
            clean = _normalized_item(item, key, 0)
            if clean["ref"] == f"board:{old_id}":
                clean["ref"] = f"board:{board['id']}"
            board["items"].append(clean)
        for value in _array(snapshot.get("links"), "links"):
            _link_add(board, {"link": value}, {}, "")
        for value in _array(snapshot.get("threads"), "threads"):
            _import_thread(board, value)
        return self._insert(board, importing=True)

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
        kind = _choice(operation.get("kind"), _OPERATIONS.keys(), "operation kind")
        encoded = _json(operation)
        previous = db.execute(
            "SELECT operation, actor FROM board_changes WHERE board_id = ? AND operation_id = ?",
            (board_id, key),
        ).fetchone()
        if previous is not None:
            if previous["operation"] != encoded or not _same_actor(
                actor, json.loads(previous["actor"])
            ):
                raise BoardConflict(f"Operation ID {key!r} is already in use", board)
            return board

        if actor["role"] == "member" and kind not in _COMMENT_OPERATIONS:
            raise BoardForbidden("Editing the board requires an editor role")
        timestamp = _timestamp()
        target = _OPERATIONS[kind](board, operation, actor, timestamp)
        board["revision"] += 1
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
