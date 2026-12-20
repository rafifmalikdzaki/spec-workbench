"""Shared application operations for the terminal and browser boards."""

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from . import design, pipeline
from .identifiers import PATH_IDENTIFIER as ID

BOARD_ROOT = "/api/boards"
REVIEW_ROOT = "/api/reviews"


class WorkspaceError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _batch_op_id(base_op, action, *identity):
    return design.digest({"op_id": base_op, "action": action, "identity": list(identity)})


@dataclass(frozen=True)
class Reply:
    value: object
    mime: str = "application/json"


def local_database(root):
    return Path(root) / ".spec-workbench" / "boards.sqlite3"


def store_directory_for(database_path):
    return Path(database_path).parent / "store"


def store_catalog_for(database_path):
    return store_directory_for(database_path) / "catalog.sqlite3"


def require_editor(actor):
    if actor["role"] not in {"editor", "admin"}:
        raise WorkspaceError("An editor is required for this operation", 403)


class Workspace:
    """One board home. Operation semantics are shared by the CLI and HTTP adapters."""

    def __init__(self, database, tree=None, *, public_origin=None):
        database = Path(database)
        store_directory = store_directory_for(database)
        self.store_directory = store_directory
        if store_catalog_for(database).is_file():
            from .review_service import ReviewService
            from .workspace_service import WorkspaceService

            self.boards = WorkspaceService(store_directory)
            self.reviews = ReviewService(store_directory)
            self.store_mode = "store"
        else:
            from .board_reviews import ReviewStore
            from .boards import BoardStore

            database.parent.mkdir(parents=True, exist_ok=True)
            mode = "shared" if public_origin else "local"
            with closing(sqlite3.connect(database)) as connection, connection:
                connection.execute(
                    "CREATE TABLE IF NOT EXISTS workspace_mode (id INTEGER PRIMARY KEY, mode TEXT)"
                )
                connection.execute(
                    "INSERT OR IGNORE INTO workspace_mode (id, mode) VALUES (1, ?)", (mode,)
                )
                saved = connection.execute(
                    "SELECT mode FROM workspace_mode WHERE id = 1"
                ).fetchone()
                if saved[0] != mode:
                    raise WorkspaceError(f"This SQLite database belongs to a {saved[0]} workspace")
            self.boards = BoardStore(database)
            self.reviews = ReviewStore(database)
            self.store_mode = "legacy"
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

    def with_open_reviews(self, board):
        return {**board, "open_reviews": self.open_reviews(board["id"])}

    def open_reviews(self, board_id):
        from .board_reviews import review_items

        return [
            review_items(state)
            for state in self.reviews.list_states(board_id)
            if state["status"] == "open"
        ]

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
                return self.with_open_reviews(self.boards.get_board(board_id))
            if action == ["changes"]:
                since = max(0, int(query.get("since", 0)))
                tail = int(query["tail"]) if "tail" in query else None
                limit = int(query["limit"]) if "limit" in query else None
                return self.boards.history(board_id, since, tail=tail, limit=limit)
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
            return self.with_open_reviews(self.boards.apply(board_id, actor, payload))
        elif action == ["layout"] and method == "POST":
            return self.layout_board(board_id, actor, payload)
        elif action == ["populate-pipeline"] and method == "POST":
            return self.populate_pipeline(board_id, actor, payload)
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

    def layout_board(self, board_id, actor, payload=None):
        require_editor(actor)
        board = self.boards.get_board(board_id)
        cards = [item for item in board["items"] if item["kind"] != "frame"]
        if not cards:
            return self.with_open_reviews(board)
        card_ids = {item["id"] for item in cards}
        outgoing = {item["id"]: [] for item in cards}
        incoming = {item["id"]: [] for item in cards}
        linked_ids = set()
        for link in board["links"]:
            src, dst = link["from"], link["to"]
            if src in card_ids and dst in card_ids and src != dst:
                outgoing[src].append(dst)
                incoming[dst].append(src)
                linked_ids.update((src, dst))

        ranks = {}
        on_stack = set()

        def rank_of(item_id):
            if item_id in ranks:
                return ranks[item_id]
            on_stack.add(item_id)
            depth = 0
            for parent in incoming.get(item_id, ()):
                if parent in on_stack:
                    continue
                depth = max(depth, 1 + rank_of(parent))
            on_stack.remove(item_id)
            ranks[item_id] = depth
            return depth

        for item_id in linked_ids:
            rank_of(item_id)

        by_rank = {}
        standalone = []
        for item in cards:
            if item["id"] in linked_ids:
                by_rank.setdefault(ranks[item["id"]], []).append(item)
            else:
                standalone.append(item)

        positions = {}
        cur_y = 60
        for r_idx in sorted(by_rank):
            row_items = by_rank[r_idx]
            cur_x = 40
            row_h = 0
            for item in row_items:
                positions[item["id"]] = (cur_x, cur_y)
                cur_x += int(item.get("width", 260)) + 48
                row_h = max(row_h, int(item.get("height", 160)))
            cur_y += row_h + 52

        if standalone:
            cols = 3
            col_x = 40
            row_h = 0
            for idx, item in enumerate(standalone):
                if idx > 0 and idx % cols == 0:
                    cur_y += row_h + 44
                    col_x = 40
                    row_h = 0
                positions[item["id"]] = (col_x, cur_y)
                col_x += int(item.get("width", 260)) + 44
                row_h = max(row_h, int(item.get("height", 160)))

        base_op = (payload or {}).get("op_id") or uuid4().hex[:16]
        operations = []
        for item in cards:
            target_pos = positions.get(item["id"])
            if not target_pos:
                continue
            nx, ny = target_pos
            if item.get("x") == nx and item.get("y") == ny:
                continue
            operations.append(
                {
                    "op_id": _batch_op_id(base_op, "layout", item["id"]),
                    "kind": "item_edit",
                    "item_id": item["id"],
                    "patch": {"x": nx, "y": ny},
                    "expected": {
                        "x": item["versions"]["x"],
                        "y": item["versions"]["y"],
                    },
                }
            )
        updated = self.boards.apply_batch(board_id, actor, operations)
        return self.with_open_reviews(updated)

    def populate_pipeline(self, board_id, actor, payload=None):
        require_editor(actor)
        if self.tree is None or self.tree.read(design.MANIFEST) is None:
            raise WorkspaceError("No design manifest is available in this workspace", 400)
        processes = design.manifest(self.tree)["processes"]
        graph = pipeline.layout(processes)
        board = self.boards.get_board(board_id)
        existing_ids = {item["id"] for item in board["items"]}
        existing_refs = {item.get("ref"): item["id"] for item in board["items"] if item.get("ref")}
        base_op = (payload or {}).get("op_id") or uuid4().hex[:16]
        operations = []

        for row in graph["rows"]:
            r_idx = row["row"]
            for c_idx, node in enumerate(row["nodes"]):
                proc_id = node["id"]
                ref = f"artifact:{proc_id}"
                if ref in existing_refs:
                    continue
                record = processes[proc_id]
                item_id = proc_id if proc_id not in existing_ids else f"proc-{proc_id}"
                if item_id in existing_ids:
                    item_id = f"{proc_id}-{uuid4().hex[:6]}"
                summary = (
                    f"Owner: {record['owner']} · "
                    f"{len(record.get('decisions', []))} decisions · "
                    f"{len(record.get('checks', []))} checks"
                )
                operations.append(
                    {
                        "op_id": _batch_op_id(base_op, "populate-add", proc_id),
                        "kind": "item_add",
                        "item": {
                            "id": item_id,
                            "kind": "card",
                            "title": node["label"],
                            "text": summary,
                            "x": 40 + c_idx * 288,
                            "y": 60 + r_idx * 192,
                            "width": 240,
                            "height": 140,
                            "ref": ref,
                        },
                    }
                )
                existing_ids.add(item_id)
                existing_refs[ref] = item_id

        existing_pairs = {(lk["from"], lk["to"]) for lk in board["links"]}
        existing_link_ids = {lk["id"] for lk in board["links"]}
        for edge in graph["edges"]:
            src_id = existing_refs.get(f"artifact:{edge['to']}")
            dst_id = existing_refs.get(f"artifact:{edge['from']}")
            if not src_id or not dst_id or (src_id, dst_id) in existing_pairs:
                continue
            link_id = f"dep-{edge['to']}-{edge['from']}"[:64]
            if link_id in existing_link_ids:
                link_id = f"{link_id[:56]}-{uuid4().hex[:6]}"
            operations.append(
                {
                    "op_id": _batch_op_id(base_op, "populate-link", edge["to"], edge["from"]),
                    "kind": "link_add",
                    "link": {
                        "id": link_id,
                        "from": src_id,
                        "to": dst_id,
                        "label": "cycle" if edge["cycle"] else "depends on",
                    },
                }
            )
            existing_pairs.add((src_id, dst_id))
            existing_link_ids.add(link_id)

        updated = self.boards.apply_batch(board_id, actor, operations)
        return self.with_open_reviews(updated)
