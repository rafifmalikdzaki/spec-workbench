"""Catalog contract: schema versioning, explicit transactions, and index ownership."""

import sqlite3
from contextlib import closing

import pytest

from spec_workbench.storage.catalog import SCHEMA_VERSION, Catalog, CatalogVersionError

DIGEST = {
    "manifest": "a" * 64,
    "part": "b" * 64,
    "orphan": "c" * 64,
    "change": "d" * 64,
}


@pytest.fixture
def catalog(tmp_path):
    return Catalog(tmp_path / "store" / "catalog.sqlite3")


def test_a_new_catalog_applies_its_migrations_once(tmp_path):
    path = tmp_path / "catalog.sqlite3"
    catalog = Catalog(path)
    with catalog.read() as db:
        assert catalog.applied_versions(db) == [SCHEMA_VERSION]
        tables = {
            row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    assert {"objects", "snapshots", "snapshot_parts", "refs", "receipts", "changes"} <= tables
    assert "sync_cursors" in tables
    reopened = Catalog(path)
    with reopened.read() as db:
        assert reopened.applied_versions(db) == [SCHEMA_VERSION]


def test_a_newer_schema_is_refused(tmp_path):
    path = tmp_path / "catalog.sqlite3"
    Catalog(path)
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.execute(
            "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
            (SCHEMA_VERSION + 1, "later"),
        )
    with pytest.raises(CatalogVersionError):
        Catalog(path)


def test_a_failed_transaction_leaves_no_rows(catalog):
    with pytest.raises(RuntimeError):
        with catalog.transaction() as db:
            catalog.record_object(db, DIGEST["manifest"], 3)
            raise RuntimeError("interrupted")
    with catalog.read() as db:
        assert db.execute("SELECT COUNT(*) FROM objects").fetchone()[0] == 0


def test_a_write_transaction_takes_the_lock_up_front(catalog):
    with catalog.transaction() as db:
        catalog.record_object(db, DIGEST["manifest"], 1)
        with closing(sqlite3.connect(catalog.path, timeout=0.1, isolation_level=None)) as other:
            with pytest.raises(sqlite3.OperationalError):
                other.execute("BEGIN IMMEDIATE")
    with catalog.read() as db:
        assert db.execute("SELECT COUNT(*) FROM objects").fetchone()[0] == 1


def test_a_snapshot_cannot_name_an_object_the_catalog_does_not_know(catalog):
    with catalog.transaction() as db:
        catalog.record_object(db, DIGEST["manifest"], 1)
        with pytest.raises(sqlite3.IntegrityError):
            catalog.record_snapshot(db, DIGEST["manifest"], "scene", {"items": DIGEST["part"]})
    with catalog.read() as db:
        assert catalog.snapshot_parts(db, DIGEST["manifest"]) == {}
        assert catalog.snapshot_kind(db, DIGEST["manifest"]) is None


def test_refs_point_at_snapshots_and_can_move(catalog):
    with catalog.transaction() as db:
        for digest in (DIGEST["manifest"], DIGEST["part"]):
            catalog.record_object(db, digest, 1)
            catalog.record_snapshot(db, digest, "scene", {})
        catalog.set_ref(db, "board:b1", DIGEST["manifest"])
    with catalog.transaction() as db:
        catalog.set_ref(db, "board:b1", DIGEST["part"])
    with catalog.read() as db:
        assert catalog.ref(db, "board:b1") == DIGEST["part"]
        assert catalog.ref(db, "board:missing") is None
        assert catalog.list_refs(db) == {"board:b1": DIGEST["part"]}


def test_list_refs_matches_a_literal_prefix(catalog):
    names = {
        "board:a_b": DIGEST["manifest"],
        "board:axb": DIGEST["part"],
        "review:100%": DIGEST["orphan"],
    }
    with catalog.transaction() as db:
        for name, digest in names.items():
            catalog.record_object(db, digest, 1)
            catalog.record_snapshot(db, digest, "scene", {})
            catalog.set_ref(db, name, digest)
    with catalog.read() as db:
        assert catalog.list_refs(db, "board:a_") == {"board:a_b": DIGEST["manifest"]}
        assert catalog.list_refs(db, "review:100%") == {"review:100%": DIGEST["orphan"]}


def test_a_reused_operation_id_with_another_fingerprint_is_refused(catalog):
    with catalog.transaction() as db:
        catalog.record_receipt(db, "review", "r1", "op1", "fingerprint-1", result="approved")
    with catalog.transaction() as db:
        with pytest.raises(sqlite3.IntegrityError):
            catalog.record_receipt(db, "review", "r1", "op1", "fingerprint-2")
    with catalog.read() as db:
        receipt = catalog.receipt(db, "review", "r1", "op1")
        assert (receipt["fingerprint"], receipt["result"]) == ("fingerprint-1", "approved")
        assert catalog.receipt(db, "review", "r1", "absent") is None
        assert [dict(row) for row in catalog.receipts(db, "review")] == [
            {
                "scope_id": "r1",
                "op_id": "op1",
                "fingerprint": "fingerprint-1",
                "result": "approved",
            }
        ]


def test_changes_are_ordered_by_sequence_with_unique_operation_ids(catalog):
    with catalog.transaction() as db:
        catalog.record_object(db, DIGEST["change"], 10)
        catalog.record_change(db, "b1", 1, "op1", "Lin", "first", "item-1", DIGEST["change"])
        catalog.record_change(db, "b1", 2, "op2", "Ari", "second", "item-2", DIGEST["change"])
    with catalog.read() as db:
        assert [row["revision"] for row in catalog.changes(db, "b1")] == [1, 2]
        assert [row["op_id"] for row in catalog.changes(db, "b1", since=1)] == ["op2"]
        assert catalog.changes(db, "b2") == []
    # Schema v3: revisions may repeat on a branch after a rewind; insertion
    # sequence defines history order, and operation ids stay unique per board.
    with catalog.transaction() as db:
        catalog.record_change(db, "b1", 2, "op9", "Lin", "again", "item-3", DIGEST["change"])
    with catalog.read() as db:
        rows = catalog.changes(db, "b1")
        assert [row["op_id"] for row in rows] == ["op1", "op2", "op9"]
        assert [row["revision"] for row in rows] == [1, 2, 2]
    with catalog.transaction() as db:
        with pytest.raises(sqlite3.IntegrityError):
            catalog.record_change(db, "b1", 3, "op1", "Lin", "again", "item-3", DIGEST["change"])


def test_sync_cursors_upsert(catalog):
    with catalog.read() as db:
        assert catalog.cursor(db, "legacy-import") is None
    with catalog.transaction() as db:
        catalog.set_cursor(db, "legacy-import", "first")
    with catalog.transaction() as db:
        catalog.set_cursor(db, "legacy-import", "second")
    with catalog.read() as db:
        assert catalog.cursor(db, "legacy-import") == "second"


def test_unreferenced_objects_lists_only_what_nothing_names(catalog):
    with catalog.transaction() as db:
        for digest in DIGEST.values():
            catalog.record_object(db, digest, 1)
        catalog.record_snapshot(db, DIGEST["manifest"], "scene", {"items": DIGEST["part"]})
        catalog.set_ref(db, "board:b1", DIGEST["manifest"])
        catalog.record_change(db, "b1", 1, "op1", "Lin", "first", "item-1", DIGEST["change"])
    with catalog.read() as db:
        assert catalog.unreferenced_objects(db) == [DIGEST["orphan"]]
