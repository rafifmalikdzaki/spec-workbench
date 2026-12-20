"""Catalog schema v3 and three-way branch merge over one store."""

import json
import sqlite3
import sys
from contextlib import closing
from datetime import UTC, datetime

import pytest

from spec_workbench import cli
from spec_workbench.storage.catalog import Catalog
from spec_workbench.storage.scene_store import canonical_json
from spec_workbench.versioning import (
    SNAPSHOT_KIND,
    MergeBranchNotFound,
    MergeConflict,
    MergeError,
    StoreVersioning,
)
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


def _refs(versioning):
    with versioning.catalog.read() as db:
        return dict(versioning.catalog.list_refs(db))


def _object_counts(versioning):
    with versioning.catalog.read() as db:
        catalog_count = db.execute("SELECT COUNT(*) FROM objects").fetchone()[0]
    return catalog_count, len(list(versioning.objects.iter_digests()))


def _run(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["spec", *argv])
    return cli.main()


def _schema1_root(store, service, versioning, board_id):
    boards = {board_id: service.scenes.latest(board_id)}
    manifest = {
        "schema": 1,
        "kind": SNAPSHOT_KIND,
        "created_at": datetime.now(UTC).isoformat(),
        "message": "legacy cut",
        "actor": "Lin",
        "boards": boards,
    }
    data = canonical_json(manifest)
    digest = versioning.objects.put_if_absent(data)
    parts = {**boards, "manifest": digest}
    with versioning.catalog.transaction() as db:
        versioning.catalog.record_object(db, digest, len(data))
        versioning.catalog.record_snapshot(db, digest, SNAPSHOT_KIND, parts)
        versioning.catalog.set_ref(db, "snapshots/latest", digest)
    return digest


def test_merge_fast_forward_moves_refs_without_new_snapshot(tmp_path):
    store = tmp_path / "store"
    service = WorkspaceService(store)
    versioning = StoreVersioning(store)
    board_id = service.create_board("Alpha study")["id"]
    _add_item(service, board_id, "op-1", "cohort")
    versioning.snapshot("base", "Lin")
    versioning.create_branch("feature")
    versioning.switch_branch("feature")
    _add_item(service, board_id, "op-f", "protocol")
    feature_snap = versioning.snapshot("feature cut", "Lin")
    versioning.switch_branch("main")
    snapshot_count = len(versioning.list_snapshots())

    result = versioning.merge_branch("feature", "Lin")

    assert result["fast_forward"] is True
    assert result["digest"] == feature_snap["digest"]
    assert len(versioning.list_snapshots()) == snapshot_count
    assert _refs(versioning)["snapshots/latest"] == feature_snap["digest"]
    assert _refs(versioning)["branches/main"] == feature_snap["digest"]
    assert {item["id"] for item in service.get_board(board_id)["items"]} == {
        "cohort",
        "protocol",
    }


def test_clean_disjoint_field_merge(tmp_path):
    store = tmp_path / "store"
    service = WorkspaceService(store)
    versioning = StoreVersioning(store)
    board_id = service.create_board("Alpha study")["id"]
    _add_item(service, board_id, "op-1", "alpha", text="base text")
    versioning.snapshot("base", "Lin")

    versioning.create_branch("feature")
    versioning.switch_branch("feature")
    _edit_item(service, board_id, "op-f-title", "alpha", {"title": "Alpha feature"})
    _add_item(service, board_id, "op-f-item", "feature-item")
    service.apply(
        board_id,
        EDITOR,
        {
            "op_id": "op-f-link",
            "kind": "link_add",
            "link": {"id": "link-1", "from": "alpha", "to": "feature-item", "label": "feat"},
        },
    )
    feature_snap = versioning.snapshot("feature cut", "Lin")

    versioning.switch_branch("main")
    _edit_item(service, board_id, "op-m-text", "alpha", {"text": "main text"})
    _add_item(service, board_id, "op-m-item", "main-item")
    main_snap = versioning.snapshot("main cut", "Lin")

    result = versioning.merge_branch("feature", "Lin")

    assert result["fast_forward"] is False
    assert result["snapshot_digest"] == result["digest"]
    assert versioning.show_snapshot(result["digest"])["parent"] == main_snap["digest"]
    assert versioning.show_snapshot(result["digest"])["message"] == "Merge branch feature"
    assert _refs(versioning)["branches/feature"] == feature_snap["digest"]
    board = service.get_board(board_id)
    alpha = _item(board, "alpha")
    assert alpha["title"] == "Alpha feature"
    assert alpha["text"] == "main text"
    assert alpha["versions"]["title"] == 2
    assert alpha["versions"]["text"] == 2
    assert {item["id"] for item in board["items"]} == {"alpha", "feature-item", "main-item"}
    assert [link["id"] for link in board["links"]] == ["link-1"]
    assert board["revision"] == 5


def test_same_field_conflict_writes_nothing(tmp_path):
    store = tmp_path / "store"
    service = WorkspaceService(store)
    versioning = StoreVersioning(store)
    board_id = service.create_board("Alpha study")["id"]
    _add_item(service, board_id, "op-1", "alpha")
    versioning.snapshot("base", "Lin")
    versioning.create_branch("feature")
    versioning.switch_branch("feature")
    _edit_item(service, board_id, "op-f", "alpha", {"title": "feature title"})
    versioning.snapshot("feature cut", "Lin")
    versioning.switch_branch("main")
    _edit_item(service, board_id, "op-m", "alpha", {"title": "main title"})
    versioning.snapshot("main cut", "Lin")
    refs_before = _refs(versioning)
    counts_before = _object_counts(versioning)

    with pytest.raises(MergeConflict) as excinfo:
        versioning.merge_branch("feature", "Lin")

    conflicts = excinfo.value.conflicts
    assert conflicts == [
        {
            "board": board_id,
            "item": "alpha",
            "field": "title",
            "ours": "main title",
            "theirs": "feature title",
        }
    ]
    assert _refs(versioning) == refs_before
    assert _object_counts(versioning) == counts_before
    assert _item(service.get_board(board_id), "alpha")["title"] == "main title"


def test_cli_merge_conflict_exits_2_with_structured_json(tmp_path, monkeypatch, capsys):
    store = tmp_path / "store"
    service = WorkspaceService(store)
    versioning = StoreVersioning(store)
    board_id = service.create_board("Alpha study")["id"]
    _add_item(service, board_id, "op-1", "alpha")
    versioning.snapshot("base", "Lin")
    versioning.create_branch("feature")
    versioning.switch_branch("feature")
    _edit_item(service, board_id, "op-f", "alpha", {"title": "feature title"})
    versioning.snapshot("feature cut", "Lin")
    versioning.switch_branch("main")
    _edit_item(service, board_id, "op-m", "alpha", {"title": "main title"})
    versioning.snapshot("main cut", "Lin")
    refs_before = _refs(versioning)
    counts_before = _object_counts(versioning)

    code = _run(monkeypatch, "store", "merge", "--to", str(store), "feature", "--json")

    captured = capsys.readouterr()
    assert code == 2
    assert "Traceback" not in captured.out + captured.err
    payload = json.loads(captured.out)
    assert payload["conflicts"] == [
        {
            "board": board_id,
            "item": "alpha",
            "field": "title",
            "ours": "main title",
            "theirs": "feature title",
        }
    ]
    assert _refs(versioning) == refs_before
    assert _object_counts(versioning) == counts_before


def test_delete_vs_edit_conflict(tmp_path):
    store = tmp_path / "store"
    service = WorkspaceService(store)
    versioning = StoreVersioning(store)
    board_id = service.create_board("Alpha study")["id"]
    _add_item(service, board_id, "op-1", "alpha")
    versioning.snapshot("base", "Lin")
    versioning.create_branch("feature")
    versioning.switch_branch("feature")
    board = service.get_board(board_id)
    service.apply(
        board_id,
        EDITOR,
        {
            "op_id": "op-f-remove",
            "kind": "item_remove",
            "item_id": "alpha",
            "expected_revision": board["revision"],
        },
    )
    versioning.snapshot("feature cut", "Lin")
    versioning.switch_branch("main")
    _edit_item(service, board_id, "op-m", "alpha", {"title": "main title"})
    versioning.snapshot("main cut", "Lin")
    refs_before = _refs(versioning)
    counts_before = _object_counts(versioning)

    with pytest.raises(MergeConflict) as excinfo:
        versioning.merge_branch("feature", "Lin")

    assert len(excinfo.value.conflicts) == 1
    conflict = excinfo.value.conflicts[0]
    assert conflict["board"] == board_id
    assert conflict["item"] == "alpha"
    assert conflict["field"] == "delete-vs-edit"
    assert conflict["ours"]["title"] == "main title"
    assert conflict["theirs"] is None
    assert _refs(versioning) == refs_before
    assert _object_counts(versioning) == counts_before


def test_thread_comment_union_from_both_sides(tmp_path):
    store = tmp_path / "store"
    service = WorkspaceService(store)
    versioning = StoreVersioning(store)
    board_id = service.create_board("Alpha study")["id"]
    _add_item(service, board_id, "op-1", "alpha")
    service.apply(
        board_id,
        EDITOR,
        {
            "op_id": "op-thread",
            "kind": "thread_add",
            "thread_id": "thread-1",
            "item_id": "alpha",
            "body": "base comment",
        },
    )
    versioning.snapshot("base", "Lin")
    versioning.create_branch("feature")
    versioning.switch_branch("feature")
    service.apply(
        board_id,
        EDITOR,
        {
            "op_id": "op-f-reply",
            "kind": "thread_reply",
            "thread_id": "thread-1",
            "comment_id": "c-feature",
            "body": "feature reply",
        },
    )
    versioning.snapshot("feature cut", "Lin")
    versioning.switch_branch("main")
    service.apply(
        board_id,
        EDITOR,
        {
            "op_id": "op-m-reply",
            "kind": "thread_reply",
            "thread_id": "thread-1",
            "comment_id": "c-main",
            "body": "main reply",
        },
    )
    versioning.snapshot("main cut", "Lin")

    result = versioning.merge_branch("feature", "Lin", message="merge threads")

    assert result["fast_forward"] is False
    assert versioning.show_snapshot(result["digest"])["message"] == "merge threads"
    thread = service.get_board(board_id)["threads"][0]
    assert {comment["id"] for comment in thread["comments"]} == {
        "thread-1",
        "c-feature",
        "c-main",
    }
    keys = [(comment["created_at"], comment["id"]) for comment in thread["comments"]]
    assert keys == sorted(keys)


def test_fast_forward_after_schema1_root(tmp_path):
    store = tmp_path / "store"
    service = WorkspaceService(store)
    versioning = StoreVersioning(store)
    board_id = service.create_board("Alpha study")["id"]
    _add_item(service, board_id, "op-1", "cohort")
    _schema1_root(store, service, versioning, board_id)

    versioning.create_branch("feature")
    versioning.switch_branch("feature")
    _add_item(service, board_id, "op-f", "protocol")
    feature_snap = versioning.snapshot("feature cut", "Lin")
    assert feature_snap["parent"] is not None
    versioning.switch_branch("main")

    result = versioning.merge_branch("feature", "Lin")

    assert result["fast_forward"] is True
    assert _refs(versioning)["snapshots/latest"] == feature_snap["digest"]
    assert {item["id"] for item in service.get_board(board_id)["items"]} == {
        "cohort",
        "protocol",
    }


def test_clean_merge_with_lca_at_schema1_root(tmp_path):
    store = tmp_path / "store"
    service = WorkspaceService(store)
    versioning = StoreVersioning(store)
    board_id = service.create_board("Alpha study")["id"]
    _add_item(service, board_id, "op-1", "alpha", text="base text")
    root = _schema1_root(store, service, versioning, board_id)

    versioning.create_branch("feature")
    versioning.switch_branch("feature")
    _edit_item(service, board_id, "op-f", "alpha", {"title": "feature title"})
    versioning.snapshot("feature cut", "Lin")
    versioning.switch_branch("main")
    _edit_item(service, board_id, "op-m", "alpha", {"text": "main text"})
    main_snap = versioning.snapshot("main cut", "Lin")
    assert main_snap["parent"] == root

    result = versioning.merge_branch("feature", "Lin")

    assert result["fast_forward"] is False
    board = service.get_board(board_id)
    alpha = _item(board, "alpha")
    assert alpha["title"] == "feature title"
    assert alpha["text"] == "main text"


def test_merge_typed_errors(tmp_path):
    store = tmp_path / "store"
    service = WorkspaceService(store)
    versioning = StoreVersioning(store)
    service.create_board("Alpha study")
    versioning.snapshot("base", "Lin")

    with pytest.raises(MergeError):
        versioning.merge_branch("main", "Lin")
    with pytest.raises(MergeBranchNotFound):
        versioning.merge_branch("nope", "Lin")
    with pytest.raises(MergeError):
        versioning.merge_branch("nope", "Lin")


def test_merge_no_common_ancestor(tmp_path):
    store = tmp_path / "empty"
    WorkspaceService(store)
    versioning = StoreVersioning(store)
    versioning.create_branch("feature")
    versioning.switch_branch("feature")
    versioning.snapshot("feature root", "Lin")
    versioning.switch_branch("main")
    versioning.snapshot("main root", "Lin")

    with pytest.raises(MergeError):
        versioning.merge_branch("feature", "Lin")


def test_cli_merge_clean_conflict_and_unknown(tmp_path, monkeypatch, capsys):
    store = tmp_path / "store"
    service = WorkspaceService(store)
    versioning = StoreVersioning(store)
    board_id = service.create_board("Alpha study")["id"]
    _add_item(service, board_id, "op-1", "alpha", text="base text")
    versioning.snapshot("base", "Lin")
    versioning.create_branch("feature")
    versioning.switch_branch("feature")
    _edit_item(service, board_id, "op-f", "alpha", {"title": "feature title"})
    versioning.snapshot("feature cut", "Lin")
    versioning.switch_branch("main")
    _edit_item(service, board_id, "op-m", "alpha", {"text": "main text"})
    versioning.snapshot("main cut", "Lin")

    code = _run(monkeypatch, "store", "merge", "--to", str(store), "feature", "--json")
    captured = capsys.readouterr()
    assert code == 0
    payload = json.loads(captured.out)
    assert payload["fast_forward"] is False
    assert payload["digest"]

    code = _run(monkeypatch, "store", "merge", "--to", str(store), "nope", "--json")
    captured = capsys.readouterr()
    assert code == 2
    assert "Traceback" not in captured.out + captured.err
    payload = json.loads(captured.out)
    assert payload["error"]
    assert payload["conflicts"] == []
