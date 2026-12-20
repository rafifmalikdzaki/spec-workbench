"""Pure board domain logic, extracted from the SQLite-backed board store.

This module holds field validation, item normalization, actor validation, the
board creation shape, import normalization, and the nine operation reducers
with field-level and board-level compare-and-swap. It imports no storage code
and needs no database handle. Given a board dict, an actor, and an operation,
:func:`apply_operation` either returns the mutated board plus the target id,
or raises one of the typed board errors defined here. It performs no
idempotency receipt checks. Receipts stay in the persistence layer, exactly
where the SQLite store has always kept them, so replaying an accepted
operation is a persistence decision rather than a domain one.

On failure :func:`apply_operation` leaves the input board untouched. The
reducers run against a deep copy, so a rejected edit cannot half-apply inside
the caller's board.
"""

import copy
import json
import math
from collections.abc import Callable, Collection
from datetime import UTC, datetime
from uuid import uuid4

from .identifiers import IdentifierError, validate_identifier

BOARD_KINDS = {"study", "master"}
ITEM_KINDS = {"note", "card", "mermaid", "frame", "link"}
DEFAULT_FIELDS = {
    "kind": "note",
    "title": "",
    "text": "",
    "x": 0,
    "y": 0,
    "width": 260,
    "height": 160,
    "ref": None,
}
ROLES = {"admin", "editor", "member"}
COMMENT_OPERATIONS = {"thread_add", "thread_reply", "thread_resolve"}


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
        self.current = public_board(current)


def public_board(board: dict) -> dict:
    """Return ``board`` without its underscore-private keys."""
    return {key: value for key, value in board.items() if not key.startswith("_")}


def encode_json(value) -> str:
    """Encode ``value`` as canonical JSON, rejecting non-JSON data."""
    try:
        return json.dumps(value, ensure_ascii=True, allow_nan=False, sort_keys=True)
    except (TypeError, ValueError, RecursionError) as exc:
        raise BoardInvalid("Expected JSON-compatible board data") from exc


def require_object(value, label: str) -> dict:
    if not isinstance(value, dict):
        raise BoardInvalid(f"Expected {label} object")
    return value


def require_array(value, label: str) -> list:
    if not isinstance(value, list):
        raise BoardInvalid(f"Expected {label} array")
    return value


def identifier(value, label: str) -> str:
    try:
        return validate_identifier(value, label)
    except IdentifierError as exc:
        raise BoardInvalid(str(exc)) from exc


def choice(value, choices: Collection[str], label: str) -> str:
    if not isinstance(value, str) or value not in choices:
        raise BoardInvalid(f"Invalid {label}")
    return value


def string_value(value, label: str, *, limit: int = 100_000, required: bool = False) -> str:
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise BoardInvalid(f"Invalid {label}")
    return value


def revision_value(value, label: str) -> int:
    if type(value) is not int or value < 0:
        raise BoardInvalid(f"Invalid {label}")
    return value


def validate_actor(value) -> dict:
    """Validate an actor and return only its identity, role, and verified flag."""
    value = require_object(value, "actor")
    if type(value.get("verified")) is not bool:
        raise BoardInvalid("Expected actor verification state")
    return {
        "id": string_value(value.get("id"), "actor identity", limit=240, required=True),
        "role": choice(value.get("role"), ROLES, "actor role"),
        "verified": value["verified"],
    }


def now_timestamp() -> str:
    return datetime.now(UTC).isoformat()


def same_actor(first: dict, second: dict) -> bool:
    return (first["id"], first["verified"]) == (second["id"], second["verified"])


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
    expected = revision_value(operation.get("expected_revision"), "expected board revision")
    if expected != board["revision"]:
        raise BoardConflict("The board changed after this operation was prepared", board)


def _field(key: str, value):
    if key == "kind":
        return choice(value, ITEM_KINDS, "item kind")
    if key in {"title", "text"}:
        return string_value(value, key, limit=240 if key == "title" else 100_000)
    if key == "ref":
        return None if value is None else string_value(value, "item reference", limit=500)
    # Bounding the numeric wire format prevents integer or floating point overflow
    # when either the browser or SQLite deserializes untrusted state.
    if type(value) not in (float, int) or abs(value) > 1e12 or not math.isfinite(value):
        raise BoardInvalid(f"Invalid item {key}")
    if key in {"width", "height"} and value <= 0:
        raise BoardInvalid(f"Item {key} must be positive")
    return value


def normalized_item(item: dict, item_id: str, revision: int) -> dict:
    return {
        "id": item_id,
        **{key: _field(key, item.get(key, default)) for key, default in DEFAULT_FIELDS.items()},
        "versions": dict.fromkeys(DEFAULT_FIELDS, revision),
    }


def _item_add(board, operation, actor, timestamp):
    item = require_object(operation.get("item"), "item")
    key = identifier(item.get("id"), "item ID")
    _reserve(board, "items", key)
    board["items"].append(normalized_item(item, key, board["revision"] + 1))
    return key


def _item_edit(board, operation, actor, timestamp):
    key = identifier(operation.get("item_id"), "item ID")
    item = _lookup(board, "items", key)
    patch = require_object(operation.get("patch"), "item patch")
    expected = require_object(operation.get("expected"), "expected versions")
    if not patch or set(patch) - DEFAULT_FIELDS.keys() or set(patch) != set(expected):
        raise BoardInvalid("Provide exactly one expected version for each patched item field")
    for field, version in expected.items():
        if revision_value(version, f"expected {field} version") != item["versions"][field]:
            raise BoardConflict(f"Item field {field!r} was changed by another edit", board)
    for field, value in patch.items():
        item[field] = _field(field, value)
        item["versions"][field] = board["revision"] + 1
    return key


def _item_remove(board, operation, actor, timestamp):
    _board_cas(board, operation)
    key = identifier(operation.get("item_id"), "item ID")
    board["items"].remove(_lookup(board, "items", key))
    board["_retired_items"].append(key)
    for link in board["links"][:]:
        if key in (link["from"], link["to"]):
            board["links"].remove(link)
            board["_retired_links"].append(link["id"])
    return key


def _link_add(board, operation, actor, timestamp):
    link = require_object(operation.get("link"), "link")
    key = identifier(link.get("id"), "link ID")
    _reserve(board, "links", key)
    source = identifier(link.get("from"), "source item ID")
    target = identifier(link.get("to"), "target item ID")
    _lookup(board, "items", source)
    _lookup(board, "items", target)
    board["links"].append(
        {
            "id": key,
            "from": source,
            "to": target,
            "label": string_value(link.get("label", ""), "label"),
        }
    )
    return key


def _link_remove(board, operation, actor, timestamp):
    key = identifier(operation.get("link_id"), "link ID")
    board["links"].remove(_lookup(board, "links", key))
    board["_retired_links"].append(key)
    return key


def _comment(key: str, body, actor: dict, timestamp: str) -> dict:
    return {
        "id": key,
        "body": string_value(body, "comment", required=True),
        "actor": actor,
        "created_at": timestamp,
    }


def _thread_add(board, operation, actor, timestamp):
    key = identifier(operation.get("thread_id"), "thread ID")
    item = identifier(operation.get("item_id"), "item ID")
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
    key = identifier(operation.get("thread_id"), "thread ID")
    thread = _lookup(board, "threads", key)
    comment = identifier(operation.get("comment_id"), "comment ID")
    if any(record["id"] == comment for record in thread["comments"]):
        raise BoardConflict(f"Comment ID {comment!r} has already been used in this thread", board)
    thread["comments"].append(_comment(comment, operation.get("body"), actor, timestamp))
    return key


def _thread_resolve(board, operation, actor, timestamp):
    key = identifier(operation.get("thread_id"), "thread ID")
    thread = _lookup(board, "threads", key)
    if actor["role"] == "member" and not same_actor(actor, thread["comments"][0]["actor"]):
        raise BoardForbidden("Only the thread author or a board editor can change its resolution")
    if type(operation.get("resolved")) is not bool:
        raise BoardInvalid("Expected thread resolution state")
    thread["resolved"] = operation["resolved"]
    return key


def _board_rename(board, operation, actor, timestamp):
    _board_cas(board, operation)
    board["title"] = string_value(operation.get("title"), "board title", limit=240, required=True)
    return board["id"]


OPERATIONS: dict[str, Callable[[dict, dict, dict, str], str]] = {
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
OPERATION_KINDS = frozenset(OPERATIONS)


def apply_operation(
    board: dict, actor: dict, operation: dict, timestamp: str | None = None
) -> tuple[dict, str]:
    """Apply one operation to ``board`` purely and return ``(board, target)``.

    The returned board is a mutated copy whose revision has already advanced.
    The input board is not modified, on success or on failure. No receipt is
    consulted or recorded here. Callers that persist boards check their own
    receipt store before calling this, and record the outcome after it
    succeeds. Pass ``timestamp`` to pin comment timestamps and change records
    to one instant, as the persistence layer did when it owned the reducers.
    """
    actor = validate_actor(actor)
    operation = require_object(operation, "operation")
    kind = choice(operation.get("kind"), OPERATION_KINDS, "operation kind")
    if actor["role"] == "member" and kind not in COMMENT_OPERATIONS:
        raise BoardForbidden("Editing the board requires an editor role")
    working = copy.deepcopy(board)
    target = OPERATIONS[kind](working, operation, actor, timestamp or now_timestamp())
    working["revision"] += 1
    return working, target


def new_board(title: str, kind: str) -> dict:
    """Return a fresh revision-zero board document with a new id."""
    return {
        "id": uuid4().hex,
        "title": string_value(title, "board title", limit=240, required=True),
        "kind": choice(kind, BOARD_KINDS, "board kind"),
        "revision": 0,
        "items": [],
        "links": [],
        "threads": [],
        "_retired_items": [],
        "_retired_links": [],
    }


def _import_thread(board: dict, thread: dict) -> None:
    thread = require_object(thread, "thread")
    key = identifier(thread.get("id"), "thread ID")
    item = identifier(thread.get("item_id"), "item ID")
    _reserve(board, "threads", key)
    if not any(record["id"] == item for record in board["items"]):
        if item not in board["_retired_items"]:
            board["_retired_items"].append(item)
    resolved = thread.get("resolved")
    comments = require_array(thread.get("comments"), "comments")
    if type(resolved) is not bool or not comments:
        raise BoardInvalid("A comment thread requires comments and a resolution state")
    imported = []
    for record in comments:
        comment = require_object(record, "comment")
        comment_id = identifier(comment.get("id"), "comment ID")
        if any(existing["id"] == comment_id for existing in imported):
            raise BoardInvalid(f"Duplicate imported comment ID {comment_id!r}")
        actor = validate_actor(comment.get("actor"))
        actor["verified"] = False
        timestamp_value = string_value(
            comment.get("created_at"), "comment timestamp", limit=50, required=True
        )
        try:
            datetime.fromisoformat(timestamp_value)
        except ValueError as exc:
            raise BoardInvalid("Invalid comment timestamp") from exc
        imported.append(_comment(comment_id, comment.get("body"), actor, timestamp_value))
    board["threads"].append(
        {"id": key, "item_id": item, "resolved": resolved, "comments": imported}
    )


def import_snapshot(snapshot: dict) -> dict:
    """Normalize an exported board snapshot into a fresh revision-zero board.

    The result carries a new id, revision-zero field versions, unverified
    comment actors, and a remapped self reference. Whether a copied master
    board keeps its kind or demotes to study depends on boards that already
    exist, so that decision stays with the persistence layer that inserts the
    board this function returns.
    """
    snapshot = require_object(snapshot, "board")
    old_id = identifier(snapshot.get("id"), "source board ID")
    board = new_board(snapshot.get("title"), snapshot.get("kind"))
    for value in require_array(snapshot.get("items"), "items"):
        item = require_object(value, "item")
        key = identifier(item.get("id"), "item ID")
        _reserve(board, "items", key)
        clean = normalized_item(item, key, 0)
        if clean["ref"] == f"board:{old_id}":
            clean["ref"] = f"board:{board['id']}"
        board["items"].append(clean)
    for value in require_array(snapshot.get("links"), "links"):
        _link_add(board, {"link": value}, {}, "")
    for value in require_array(snapshot.get("threads"), "threads"):
        _import_thread(board, value)
    return board
