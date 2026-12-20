"""Branch-scoped board revisions over the catalog and versioning store."""

import sqlite3
from contextlib import closing

from spec_workbench.storage.catalog import SCHEMA_VERSION, Catalog
from spec_workbench.versioning import CURRENT_BRANCH_CURSOR, StoreVersioning
from spec_workbench.workspace_service import WorkspaceService

EDITOR = {"id": "Lin", "role": "editor", "verified": True}
CHANGE_DIGEST = "d" * 64

LEGACY_CHANGES_DDL = """
    CREATE TABLE changes (
        board_id TEXT NOT NULL,
        revision INTEGER NOT NULL,
        op_id TEXT NOT NULL,
        actor TEXT NOT NULL,
        created_at TEXT NOT NULL,
        target TEXT NOT NULL,
        object TEXT NOT NULL REFERENCES objects(digest),
        PRIMARY KEY (board_id, revision),
        UNIQUE (board_id, op_id)
    )
    """


def _add_item(service, board_id, op_id, item_id):
    return service.apply(
        board_id,
        EDITOR,
        {
            "op_id": op_id,
            "kind": "item_add",
            "item": {"id": item_id, "kind": "card", "title": item_id},
        },
    )


def _item_ids(service, board_id):
    return {item["id"] for item in service.get_board(board_id)["items"]}


def _op_ids(changes):
    return [entry["op_id"] for entry in changes]


def test_catalog_migrates_v1_changes_onto_main(tmp_path):
    path = tmp_path / "catalog.sqlite3"
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.execute(
            "CREATE TABLE schema_migrations ("
            " version INTEGER PRIMARY KEY,"
            " applied_at TEXT NOT NULL)"
        )
        db.execute(
            "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
            (SCHEMA_VERSION - 1, "before"),
        )
        db.execute(
            "CREATE TABLE objects ("
            " digest TEXT PRIMARY KEY,"
            " size INTEGER NOT NULL,"
            " created_at TEXT NOT NULL)"
        )
        db.execute(
            "CREATE TABLE sync_cursors ("
            " name TEXT PRIMARY KEY,"
            " cursor TEXT NOT NULL,"
            " updated_at TEXT NOT NULL)"
        )
        db.execute(LEGACY_CHANGES_DDL)
        db.execute(
            "INSERT INTO objects (digest, size, created_at) VALUES (?, ?, ?)",
            (CHANGE_DIGEST, 1, "before"),
        )
        db.execute(
            "INSERT INTO changes (board_id, revision, op_id, actor, created_at, target, object)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("b1", 1, "op1", "Lin", "first", "item-1", CHANGE_DIGEST),
        )

    catalog = Catalog(path)
    with catalog.read() as db:
        assert catalog.applied_versions(db) == [SCHEMA_VERSION - 1, SCHEMA_VERSION]
        assert catalog.current_branch(db) == "main"
        rows = catalog.changes(db, "b1")
        assert [(row["branch"], row["revision"], row["op_id"]) for row in rows] == [
            ("main", 1, "op1")
        ]
        assert catalog.changes(db, "b1", branch="feature") == []

    with catalog.transaction() as db:
        catalog.record_change(
            db, "b1", 1, "op-feature", "Lin", "feature", "item-2", CHANGE_DIGEST, branch="feature"
        )
        catalog.record_change(db, "b1", 2, "op2", "Lin", "second", "item-3", CHANGE_DIGEST)

    with catalog.read() as db:
        assert [row["revision"] for row in catalog.changes(db, "b1")] == [1, 2]
        assert [row["op_id"] for row in catalog.changes(db, "b1", branch="feature")] == [
            "op-feature"
        ]
    # Schema v3 removed revision uniqueness: a rewound branch may record the
    # same revision again, and sequence order keeps the history coherent.
    with catalog.transaction() as db:
        catalog.record_change(
            db, "b1", 1, "op9", "Lin", "again", "item-4", CHANGE_DIGEST, branch="main"
        )
    with catalog.read() as db:
        main_rows = catalog.changes(db, "b1", branch="main")
        assert [row["op_id"] for row in main_rows] == ["op1", "op2", "op9"]

    with catalog.transaction() as db:
        catalog.set_cursor(db, CURRENT_BRANCH_CURSOR, "feature")
    with catalog.read() as db:
        assert catalog.current_branch(db) == "feature"
        assert [row["op_id"] for row in catalog.changes(db, "b1")] == ["op-feature"]


def test_same_revision_on_two_branches_both_land(tmp_path):
    store = tmp_path / "store"
    service = WorkspaceService(store)
    versioning = StoreVersioning(store)
    board_id = service.create_board("Alpha study")["id"]
    _add_item(service, board_id, "op-1", "cohort")
    versioning.snapshot("main cut", "Lin")

    versioning.create_branch("feature")
    versioning.switch_branch("feature")
    feature_operation = {
        "op_id": "op-feature",
        "kind": "item_add",
        "item": {"id": "protocol", "kind": "card", "title": "Protocol"},
    }
    feature_board = service.apply(board_id, EDITOR, feature_operation)
    assert feature_board["revision"] == 2
    versioning.snapshot("feature cut", "Lin")

    versioning.switch_branch("main")
    assert service.get_board(board_id)["revision"] == 1
    assert _item_ids(service, board_id) == {"cohort"}
    main_operation = {
        "op_id": "op-main",
        "kind": "item_add",
        "item": {"id": "analysis", "kind": "card", "title": "Analysis"},
    }
    main_board = service.apply(board_id, EDITOR, main_operation)
    assert main_board["revision"] == 2
    assert _item_ids(service, board_id) == {"cohort", "analysis"}

    main_history = service.history(board_id)
    assert _op_ids(main_history["changes"]) == ["op-1", "op-main"]
    assert [entry["revision"] for entry in main_history["changes"]] == [1, 2]
    assert main_history["revision"] == 2
    assert service.changes(board_id, 0) == main_history["changes"]
    assert service.changes(board_id, 0, branch="main") == main_history["changes"]

    feature_history = service.history(board_id, branch="feature")
    assert _op_ids(feature_history["changes"]) == ["op-feature"]
    assert [entry["revision"] for entry in feature_history["changes"]] == [2]
    assert _op_ids(service.changes(board_id, 0, branch="feature")) == ["op-feature"]

    with service.catalog.read() as db:
        rows = db.execute(
            "SELECT branch, revision, op_id FROM changes WHERE board_id = ?"
            " ORDER BY branch, revision",
            (board_id,),
        ).fetchall()
    assert [(row["branch"], row["revision"], row["op_id"]) for row in rows] == [
        ("feature", 2, "op-feature"),
        ("main", 1, "op-1"),
        ("main", 2, "op-main"),
    ]

    assert service.apply(board_id, EDITOR, feature_operation) == main_board
    assert _op_ids(service.history(board_id)["changes"]) == ["op-1", "op-main"]

    versioning.switch_branch("feature")
    assert service.apply(board_id, EDITOR, feature_operation) == feature_board
    assert service.apply(board_id, EDITOR, main_operation) == feature_board
    assert _item_ids(service, board_id) == {"cohort", "protocol"}
    assert _op_ids(service.history(board_id)["changes"]) == ["op-feature"]

    versioning.switch_branch("main")
    assert _op_ids(service.history(board_id)["changes"]) == ["op-1", "op-main"]


def test_restore_to_older_snapshot_then_edit_on_new_branch(tmp_path):
    store = tmp_path / "store"
    service = WorkspaceService(store)
    versioning = StoreVersioning(store)
    board_id = service.create_board("Alpha study")["id"]
    _add_item(service, board_id, "op-1", "cohort")
    old_snapshot = versioning.snapshot("old cut", "Lin")
    _add_item(service, board_id, "op-main", "main-item")
    versioning.snapshot("main cut", "Lin")

    versioning.create_branch("feature")
    versioning.switch_branch("feature")
    assert service.get_board(board_id)["revision"] == 2

    versioning.restore_board(board_id, old_snapshot["digest"])
    restored = service.get_board(board_id)
    assert restored["revision"] == 1
    assert _item_ids(service, board_id) == {"cohort"}

    edited = _add_item(service, board_id, "op-after-restore", "restored-item")
    assert edited["revision"] == 2
    assert _item_ids(service, board_id) == {"cohort", "restored-item"}

    feature_history = service.history(board_id)
    assert _op_ids(feature_history["changes"]) == ["op-after-restore"]
    assert [entry["revision"] for entry in feature_history["changes"]] == [2]
    assert feature_history["revision"] == 2

    main_history = service.history(board_id, branch="main")
    assert _op_ids(main_history["changes"]) == ["op-1", "op-main"]
    assert [entry["revision"] for entry in main_history["changes"]] == [1, 2]
