"""Shared application operations for the terminal and browser boards."""

import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from . import design

ID = re.compile(r"[A-Za-z0-9_.@-]{1,80}\Z")
BOARD_ROOT = "/api/boards"
REVIEW_ROOT = "/api/reviews"


class WorkspaceError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Reply:
    value: object
    mime: str = "application/json"


def local_database(root):
    return Path(root) / ".spec-workbench" / "boards.sqlite3"


def require_editor(actor):
    if actor["role"] not in {"editor", "admin"}:
        raise WorkspaceError("An editor is required for this operation", 403)


class Workspace:
    """One board home. Operation semantics are shared by the CLI and HTTP adapters."""

    def __init__(self, database, tree=None, *, public_origin=None):
        from .board_reviews import ReviewStore
        from .boards import BoardStore

        database = Path(database)
        database.parent.mkdir(parents=True, exist_ok=True)
        mode = "shared" if public_origin else "local"
        with closing(sqlite3.connect(database)) as connection, connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS workspace_mode (id INTEGER PRIMARY KEY, mode TEXT)"
            )
            connection.execute(
                "INSERT OR IGNORE INTO workspace_mode (id, mode) VALUES (1, ?)", (mode,)
            )
            saved = connection.execute("SELECT mode FROM workspace_mode WHERE id = 1").fetchone()
            if saved[0] != mode:
                raise WorkspaceError(f"This SQLite database belongs to a {saved[0]} workspace")
        self.boards = BoardStore(database)
        self.reviews = ReviewStore(database)
        self.tree = tree
        self.public_origin = public_origin

    @staticmethod
    def handles(path):
        return path.split("/")[1:3] in (["api", "boards"], ["api", "reviews"])

    def overview(self):
        boards = self.boards.list_boards()
        if not any(board["kind"] == "master" for board in boards):
            self.boards.create_board("Masterboard", "master")
            boards = self.boards.list_boards()
        return {
            "boards": [self.board_summary(board) for board in boards],
        }

    def board_summary(self, board):
        rows = self.reviews.list_reviews(board["id"])
        current = max(rows, key=lambda item: item["created_at"], default=None)
        approved = max(
            (row for row in rows if row["status"] == "approved"),
            key=lambda item: item["created_at"],
            default=None,
        )
        return {**board, "review_status": current, "approved_review": approved}

    def with_review_items(self, board):
        return {**board, "review_items": self.open_review_items(board["id"])}

    def open_review_items(self, board_id):
        from .board_reviews import review_items

        open_reviews = [
            state for state in self.reviews.list_states(board_id) if state["status"] == "open"
        ]
        latest = max(open_reviews, key=lambda item: item["created_at"], default=None)
        return review_items(latest) if latest else None

    def pinned_references(self, snapshot, payload):
        selected = payload.get("item_ids") or [item["id"] for item in snapshot["items"]]
        references = {}
        for item in snapshot["items"]:
            ref = item.get("ref")
            if item["id"] not in selected or not ref:
                continue
            if ref.startswith("board:"):
                identity = ref.removeprefix("board:")
                summary = next(
                    (entry for entry in self.boards.list_boards() if entry["id"] == identity),
                    None,
                )
                if summary is None:
                    references[ref] = {"available": False}
                    continue
                status = self.board_summary(summary)["approved_review"]
                references[ref] = {
                    "available": True,
                    "title": summary["title"],
                    "revision": summary["revision"],
                    "review": status,
                }
            elif ref.startswith("review:"):
                from .board_reviews import ReviewNotFound

                try:
                    pinned = self.reviews.get_review(ref.removeprefix("review:"))
                except ReviewNotFound:
                    references[ref] = {"available": False}
                    continue
                references[ref] = {
                    "available": True,
                    "id": pinned["id"],
                    "digest": pinned["digest"],
                    "title": pinned["snapshot"]["title"],
                    "status": pinned["status"],
                }
            elif ref.startswith("artifact:"):
                source = self.read_artifact(ref.removeprefix("artifact:"))
                references[ref] = {"available": True, **source} if source else {"available": False}
        for ref in payload.get("evidence", []):
            if not isinstance(ref, str) or not ref.startswith("reports/evidence/"):
                continue
            if self.tree is None:
                references[ref] = {"available": False}
                continue
            path = design.verify_path(ref)
            raw = self.tree.read(path)
            if raw is None:
                references[ref] = {"available": False}
                continue
            run = design.evidence_snapshot(raw)
            references[ref] = {"available": True, "hash": design.sha(raw), "run": run}
        return references

    def read_artifact(self, identity):
        if self.tree is None or self.tree.read(design.MANIFEST) is None:
            return None
        registry = design.artifacts(design.manifest(self.tree))
        record = registry.get(identity)
        if record is None:
            return None
        raw = self.tree.read(record["path"])
        if raw is None:
            return None
        return {
            "path": record["path"],
            "kind": record["kind"],
            "source": raw.decode(),
            "hash": design.sha(raw),
        }

    def handle(self, method, path, query, actor, payload=None):
        parts = path.split("/")[2:]
        if any(not ID.fullmatch(part) for part in parts):
            raise WorkspaceError("Invalid board or review path", 404)
        if method == "POST" and not isinstance(payload, dict):
            raise WorkspaceError("Expected a JSON object")
        if parts[0] == "boards":
            return Reply(self.board_action(method, parts[1:], query, actor, payload))
        return self.review_action(method, parts[1:], query, actor, payload)

    def board_action(self, method, parts, query, actor, payload):
        if not parts:
            if method == "GET":
                return self.overview()
            require_editor(actor)
            self.overview()
            return self.boards.create_board(payload["title"], payload.get("kind", "study"))
        if parts == ["import"] and method == "POST":
            require_editor(actor)
            if payload.get("schema") != 1 or not isinstance(payload.get("board"), dict):
                raise WorkspaceError("Expected a version 1 board export")
            self.overview()
            return self.boards.import_board(payload["board"])

        board_id = parts[0]
        action = parts[1:]
        if method == "GET":
            if not action:
                return self.with_review_items(self.boards.get_board(board_id))
            if action == ["changes"]:
                since = max(0, int(query.get("since", 0)))
                changes = self.boards.changes(board_id, since)
                revision = self.boards.get_board(board_id)["revision"]
                return {"changes": changes, "revision": revision}
            if action == ["export"]:
                return {"schema": 1, "board": self.boards.get_board(board_id)}
            if action == ["context"]:
                board = self.boards.get_board(board_id)
                selected = set(query.get("items", "").split(",")) - {""}
                if not selected:
                    selected = {item["id"] for item in board["items"]}
                unknown = selected - {item["id"] for item in board["items"]}
                if unknown:
                    raise WorkspaceError(f"Unknown board items: {', '.join(sorted(unknown))}")
                return {
                    "schema": 1,
                    "id": board["id"],
                    "title": board["title"],
                    "revision": board["revision"],
                    "items": [item for item in board["items"] if item["id"] in selected],
                    "links": [
                        link for link in board["links"] if {link["from"], link["to"]} <= selected
                    ],
                    "references": self.pinned_references(board, {"item_ids": sorted(selected)}),
                }
            if action == ["reviews"]:
                self.boards.get_board(board_id)
                return {"reviews": self.reviews.list_reviews(board_id)}
        elif action == ["ops"]:
            return self.with_review_items(self.boards.apply(board_id, actor, payload))
        elif action == ["reviews"]:
            require_editor(actor)
            snapshot = self.boards.get_board(board_id)
            snapshot["references"] = self.pinned_references(snapshot, payload)
            if self.public_origin:
                snapshot["public_origin"] = self.public_origin
            return self.reviews.create_review(snapshot, actor, payload)
        raise WorkspaceError("Board operation not found", 404)

    def review_action(self, method, parts, query, actor, payload):
        if len(parts) == 1 and method == "GET":
            return Reply(self.reviews.get_review(parts[0]))
        if len(parts) == 2:
            review_id, action = parts
            if action == "ops" and method == "POST":
                return Reply(self.reviews.apply(review_id, actor, payload))
            if action == "export" and method == "GET":
                style = query.get("format", "json")
                if style not in {"json", "markdown"}:
                    raise WorkspaceError("Use json or markdown export")
                content = self.reviews.export(review_id, style)
                return (
                    Reply(content)
                    if style == "json"
                    else Reply(content, "text/markdown; charset=utf-8")
                )
        raise WorkspaceError("Review operation not found", 404)
