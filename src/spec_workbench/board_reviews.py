"""Pinned design reviews, decisions, and portable review records."""

import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

from .board_review_export import _markdown, _public_export, review_items, summary
from .board_review_state import _HANDLERS, _apply
from .board_review_validation import (
    DEFAULT_CHECKS,
    ReviewConflict,
    ReviewError,
    ReviewForbidden,
    ReviewInvalid,
    ReviewNotFound,
    _actor,
    _id,
    _mapping,
    _pin,
    _time,
)
from .design import digest

__all__ = [
    "DEFAULT_CHECKS",
    "ReviewConflict",
    "ReviewError",
    "ReviewForbidden",
    "ReviewInvalid",
    "ReviewNotFound",
    "ReviewStore",
    "review_items",
    "summary",
]


class ReviewStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS board_review (
                    id TEXT PRIMARY KEY,
                    board_id TEXT NOT NULL,
                    state TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS board_review_board_id ON board_review(board_id);
                CREATE TABLE IF NOT EXISTS board_review_creation (
                    board_id TEXT NOT NULL,
                    op_id TEXT NOT NULL,
                    fingerprint TEXT NOT NULL,
                    review_id TEXT NOT NULL REFERENCES board_review(id),
                    PRIMARY KEY (board_id, op_id)
                );
                CREATE TABLE IF NOT EXISTS board_review_receipt (
                    review_id TEXT NOT NULL REFERENCES board_review(id),
                    op_id TEXT NOT NULL,
                    fingerprint TEXT NOT NULL,
                    PRIMARY KEY (review_id, op_id)
                );
            """)

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.execute("PRAGMA foreign_keys = ON")
        return db

    @contextmanager
    def _write(self):
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    @staticmethod
    def _get(db, review_id):
        identifier = _id(review_id, "Review")
        row = db.execute("SELECT state FROM board_review WHERE id = ?", (identifier,)).fetchone()
        if row is None:
            raise ReviewNotFound("Design review was not found.")
        return json.loads(row[0])

    def create_review(self, board_snapshot, actor, payload):
        actor = _actor(actor)
        if actor["role"] not in {"editor", "admin"}:
            raise ReviewForbidden("Only editors may open a design review.")
        board_id = _id(_mapping(board_snapshot, "Board").get("id"), "Board")
        payload = _mapping(payload, "Review")
        op_id = payload.get("op_id")
        fingerprint = None
        if op_id is not None:
            op_id = _id(op_id, "Create operation")
            fingerprint = digest({"actor": actor["id"], "payload": payload})
        with self._write() as db:
            if op_id is not None:
                receipt = db.execute(
                    "SELECT fingerprint, review_id FROM board_review_creation "
                    "WHERE board_id = ? AND op_id = ?",
                    (board_id, op_id),
                ).fetchone()
                if receipt:
                    state = self._get(db, receipt[1])
                    if receipt[0] != fingerprint:
                        raise ReviewConflict("Create operation identifier was already used.", state)
                    return state
            snapshot = _pin(board_snapshot, actor, payload)
            if snapshot["predecessor"]:
                previous = self._get(db, snapshot["predecessor"])
                if previous["snapshot"]["board"]["id"] != snapshot["board"]["id"]:
                    raise ReviewInvalid("The previous review must come from the same board.")
            state = {
                "id": uuid4().hex,
                "revision": 0,
                "status": "open",
                "snapshot": snapshot,
                "digest": digest(snapshot),
                "created_at": _time(),
                "comments": [],
                "judgments": [],
                "blockers": [],
                "approvals": [],
                "events": [],
            }
            db.execute(
                "INSERT INTO board_review VALUES (?, ?, ?)",
                (state["id"], board_id, json.dumps(state)),
            )
            if op_id is not None:
                db.execute(
                    "INSERT INTO board_review_creation VALUES (?, ?, ?, ?)",
                    (board_id, op_id, fingerprint, state["id"]),
                )
        return state

    def list_reviews(self, board_id):
        return [summary(state) for state in self.list_states(board_id)]

    def list_states(self, board_id):
        board_id = _id(board_id, "Board")
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT state FROM board_review WHERE board_id = ? ORDER BY rowid DESC",
                (board_id,),
            )
            return [json.loads(row[0]) for row in rows]

    def get_review(self, review_id):
        with closing(self._connect()) as db:
            return self._get(db, review_id)

    def apply(self, review_id, actor, operation):
        actor = _actor(actor)
        operation = _mapping(operation, "Review operation")
        op_id = _id(operation.get("op_id"), "Operation")
        kind = operation.get("kind")
        if not isinstance(kind, str) or kind not in _HANDLERS:
            raise ReviewInvalid("Unknown review operation.")
        fingerprint = digest({"actor": actor["id"], "operation": operation})
        with self._write() as db:
            state = self._get(db, review_id)
            receipt = db.execute(
                "SELECT fingerprint FROM board_review_receipt WHERE review_id = ? AND op_id = ?",
                (review_id, op_id),
            ).fetchone()
            if receipt is not None:
                if receipt[0] != fingerprint:
                    raise ReviewConflict("Operation identifier was already used.", state)
                return state
            try:
                _apply(state, actor, operation)
            except ReviewConflict as error:
                error.current = state
                raise
            db.execute(
                "UPDATE board_review SET state = ? WHERE id = ?", (json.dumps(state), review_id)
            )
            db.execute(
                "INSERT INTO board_review_receipt VALUES (?, ?, ?)", (review_id, op_id, fingerprint)
            )
        return state

    def export(self, review_id, format="json"):
        record = _public_export(self.get_review(review_id))
        if format == "json":
            return record
        if format == "markdown":
            return _markdown(record)
        raise ReviewInvalid("Export format must be json or markdown.")
