"""Catalog schema v3 and three-way branch merge over one store."""

import sqlite3
from contextlib import closing

import pytest

from spec_workbench.storage.catalog import Catalog
from spec_workbench.versioning import StoreVersioning
from spec_workbench.workspace_service import WorkspaceService

EDITOR = {"id": "Lin", "role": "editor", "verified": True}
CHANGE_DIGEST = "d" * 64
OTHER_DIGEST = "e" * 64

V2_CHANGES_DDL = """
    CREATE TABLE changes (
        board_id TEXT NOT NULL,
        branch TEXT NOT NULL DEFAULT 'main',
        revision INTEGER NOT NULL,
        op_id TEXT NOT NULL,
        actor TEXT NOT NULL,
        created_at TEXT NOT NULL,
        target TEXT NOT NULL,
        object TEXT NOT NULL REFERENCES objects(digest),
        PRIMARY KEY (board_id, branch, revision),
        UNIQUE (board_id, op_id)
    )
    """


def _add_item(service, board_id, op_id, item_id, **fields):
    item = {"id": item_id, "kind": "card", "title": item_id}
    item.update(fields)
    return service.apply(
        board_id,
        EDITOR,
        {"op_id": op_id, "kind": "item_add", "item": item},
    )


def _edit_item(service, board_id, op_id, item_id, patch):
    board = service.get_board(board_id)
    item = next(entry for entry in board["items"] if entry["id"] == item_id)
    expected = {field: item["versions"][field] for field in patch}
    return service.apply(
        board_id,
        EDITOR,
        {
            "op_id": op_id,
            "kind": "item_edit",
            "item_id": item_id,
            "patch": patch,
            "expected": expected,
        },
    )


def _item(board, item_id):
    return next(entry for entry in board["items"] if entry["id"] == item_id)


def _op_ids(changes):
    return [entry["op_id"] for entry in changes]


def _v2_catalog(tmp_path):
    path = tmp_path / "catalog.sqlite3"
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute(
            "CREATE TABLE schema_migrations ("
            " version INTEGER PRIMARY KEY,"
            " applied_at TEXT NOT NULL)"
        )
        db.execute("INSERT INTO schema_migrations VALUES (1, 'before'), (2, 'before')")
        db.execute(
            "CREATE TABLE objects ("
            " digest TEXT PRIMARY KEY,"
            " size INTEGER NOT NULL,"
            " created_at TEXT NOT NULL)"
        )
        db.execute("INSERT INTO objects VALUES (?, 1, 'before')", (CHANGE_DIGEST,))
        db.execute("INSERT INTO objects VALUES (?, 1, 'before')", (OTHER_DIGEST,))
        db.execute(
            "CREATE TABLE sync_cursors ("
            " name TEXT PRIMARY KEY,"
            " cursor TEXT NOT NULL,"
            " updated_at TEXT NOT NULL)"
        )
        db.execute(V2_CHANGES_DDL)
        rows = [
            ("b1", "main", 2, "op2", "Lin", "second", "item-2", CHANGE_DIGEST),
            ("b1", "main", 1, "op1", "Lin", "first", "item-1", CHANGE_DIGEST),
            ("b1", "feature", 1, "op-feature", "Ari", "feat", "item-f", OTHER_DIGEST),
            ("b2", "main", 1, "op-b2", "Lin", "other", "item-b2", OTHER_DIGEST),
        ]
        db.executemany(
            "INSERT INTO changes"
            " (board_id, branch, revision, op_id, actor, created_at, target, object)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
    return path


def test_v2_to_v3_migration_preserves_rows_in_insertion_order(tmp_path):
    path = _v2_catalog(tmp_path)

    catalog = Catalog(path)

    with catalog.read() as db:
        assert catalog.applied_versions(db) == [1, 2, 3]
        rows = db.execute(
            "SELECT seq, board_id, branch, revision, op_id, object FROM changes ORDER BY seq"
        ).fetchall()
        assert [
            (row["seq"], row["board_id"], row["branch"], row["revision"], row["op_id"])
            for row in rows
        ] == [
            (1, "b1", "main", 2, "op2"),
            (2, "b1", "main", 1, "op1"),
            (3, "b1", "feature", 1, "op-feature"),
            (4, "b2", "main", 1, "op-b2"),
        ]
        assert [row["object"] for row in rows] == [
            CHANGE_DIGEST,
            CHANGE_DIGEST,
            OTHER_DIGEST,
            OTHER_DIGEST,
        ]
        main_changes = catalog.changes(db, "b1")
        assert [row["seq"] for row in main_changes] == [1, 2]
        assert [row["op_id"] for row in main_changes] == ["op2", "op1"]

    with catalog.transaction() as db:
        seq = catalog.record_change(
            db, "b1", 2, "op2-again", "Lin", "again", "item-3", CHANGE_DIGEST, branch="main"
        )
        assert seq == 5
        with pytest.raises(sqlite3.IntegrityError):
            catalog.record_change(
                db, "b1", 9, "op2", "Lin", "dupe-op", "item-4", CHANGE_DIGEST, branch="main"
            )

    with catalog.read() as db:
        rows = catalog.changes(db, "b1")
        assert [(row["seq"], row["revision"], row["op_id"]) for row in rows] == [
            (1, 2, "op2"),
            (2, 1, "op1"),
            (5, 2, "op2-again"),
        ]


def test_same_branch_restore_rewind_then_reedit_succeeds(tmp_path):
    store = tmp_path / "store"
    service = WorkspaceService(store)
    versioning = StoreVersioning(store)
    board_id = service.create_board("Alpha study")["id"]
    _add_item(service, board_id, "op-1", "cohort")
    first_snap = versioning.snapshot("first cut", "Lin")
    _add_item(service, board_id, "op-2", "protocol")
    versioning.snapshot("second cut", "Lin")

    versioning.restore_board(board_id, first_snap["digest"])
    assert service.get_board(board_id)["revision"] == 1

    edited = _add_item(service, board_id, "op-3", "restored-item")
    assert edited["revision"] == 2

    history = service.history(board_id)
    assert _op_ids(history["changes"]) == ["op-1", "op-2", "op-3"]
    assert [entry["revision"] for entry in history["changes"]] == [1, 2, 2]
    assert history["revision"] == 2


def test_same_revision_on_two_branches_still_lands(tmp_path):
    store = tmp_path / "store"
    service = WorkspaceService(store)
    versioning = StoreVersioning(store)
    board_id = service.create_board("Alpha study")["id"]
    _add_item(service, board_id, "op-1", "cohort")
    versioning.snapshot("main cut", "Lin")

    versioning.create_branch("feature")
    versioning.switch_branch("feature")
    _add_item(service, board_id, "op-feature", "protocol")
    versioning.snapshot("feature cut", "Lin")

    versioning.switch_branch("main")
    _add_item(service, board_id, "op-main", "analysis")

    assert _op_ids(service.history(board_id)["changes"]) == ["op-1", "op-main"]
    assert _op_ids(service.history(board_id, branch="feature")["changes"]) == ["op-feature"]
