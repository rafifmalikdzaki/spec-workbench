"""Migration contract: the source is read-only, apply verifies before it completes."""

import json
import sqlite3
from contextlib import closing

import pytest

from spec_workbench import migration
from spec_workbench.board_review_export import _public_export
from spec_workbench.board_review_validation import DEFAULT_CHECKS
from spec_workbench.board_reviews import ReviewStore
from spec_workbench.boards import BoardStore
from spec_workbench.design import digest as legacy_digest
from spec_workbench.migration import MigrationError, migrate
from spec_workbench.storage.catalog import Catalog
from spec_workbench.storage.object_store import FilesystemObjectStore
from spec_workbench.storage.scene_store import SceneStore

EDITOR = {"id": "Lin", "role": "editor", "verified": True}
REVIEWER = {"id": "reviewer", "role": "member", "verified": True}


def rows(path, sql):
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute(sql)]


def review_payload(op_id, **changes):
    return {
        "op_id": op_id,
        "title": "Verify outcome",
        "objective": "Evaluate whether batching changes the outcome.",
        "rationale": "Avoid leakage during analysis.",
        "owner": "owner",
        "results": "Compare against a held-out cohort.",
        "reviewers": [REVIEWER["id"]],
        "item_ids": ["cohort"],
        "checklist": ["Record the cohort lock."],
        "review_kind": "design",
        **changes,
    }


@pytest.fixture
def legacy(tmp_path):
    path = tmp_path / "legacy" / "boards.sqlite3"
    boards = BoardStore(path)
    reviews = ReviewStore(path)
    boards.create_board("Masterboard", "master")
    study = boards.create_board("Study A")
    boards.apply(
        study["id"],
        EDITOR,
        {"op_id": "op-1", "kind": "item_add", "item": {"id": "cohort", "kind": "card", "x": 40}},
    )
    boards.apply(
        study["id"],
        EDITOR,
        {"op_id": "op-2", "kind": "item_add", "item": {"id": "protocol", "kind": "link"}},
    )
    boards.apply(
        study["id"],
        EDITOR,
        {
            "op_id": "op-3",
            "kind": "link_add",
            "link": {"id": "dep", "from": "cohort", "to": "protocol"},
        },
    )
    boards.apply(
        study["id"],
        EDITOR,
        {
            "op_id": "op-4",
            "kind": "thread_add",
            "thread_id": "t1",
            "item_id": "cohort",
            "body": "Why",
        },
    )
    boards.apply(
        study["id"],
        EDITOR,
        {"op_id": "op-5", "kind": "item_remove", "item_id": "protocol", "expected_revision": 4},
    )
    approved = reviews.create_review(
        boards.get_board(study["id"]), EDITOR, review_payload("create-1")
    )
    reviews.apply(
        approved["id"],
        REVIEWER,
        {"kind": "comment", "op_id": "rc-1", "body": "Clear.", "item_id": "cohort"},
    )
    for check in approved["snapshot"]["checklist"]:
        reviews.apply(
            approved["id"],
            REVIEWER,
            {
                "kind": "judge",
                "op_id": f"judge-{check['id']}",
                "check_id": check["id"],
                "passed": True,
            },
        )
    reviews.apply(
        approved["id"],
        REVIEWER,
        {"kind": "approve", "op_id": "approve-1", "digest": approved["digest"]},
    )
    blocked = reviews.create_review(
        boards.get_board(study["id"]), EDITOR, review_payload("create-2")
    )
    reviews.apply(
        blocked["id"],
        REVIEWER,
        {
            "kind": "block",
            "op_id": "block-1",
            "check_id": DEFAULT_CHECKS[0][0],
            "body": "Name the owner.",
        },
    )
    return path


@pytest.fixture
def destination(tmp_path):
    return tmp_path / "store"


def opened(destination):
    return SceneStore(FilesystemObjectStore(destination), Catalog(destination / "catalog.sqlite3"))


def test_a_dry_run_plans_without_writing(legacy, destination):
    report = migrate(legacy, destination)
    assert report.dry_run and report.status == "planned" and report.verified
    assert report.counts["boards"] == 2
    assert report.counts["changes"] == 5
    assert report.counts["reviews"] == 2
    assert report.counts["creation_receipts"] == 2
    assert report.counts["review_receipts"] == len(
        rows(legacy, "SELECT * FROM board_review_receipt")
    )
    assert report.counts["objects"] > 0
    assert set(report.digests["boards"]) == {
        row["id"] for row in rows(legacy, "SELECT id FROM board_states")
    }
    assert set(report.digests["reviews"]) == {
        row["id"] for row in rows(legacy, "SELECT id FROM board_review")
    }
    assert not destination.exists()


def test_apply_preserves_every_board_document(legacy, destination):
    report = migrate(legacy, destination, apply=True)
    assert report.status == "applied" and report.verified
    store = opened(destination)
    for row in rows(legacy, "SELECT id, state FROM board_states"):
        loaded = store.load_scene(store.latest(row["id"]))
        assert loaded == json.loads(row["state"])
        assert store.verify(store.latest(row["id"])) == []


def test_apply_preserves_revisions_retired_ids_and_field_versions(legacy, destination):
    migrate(legacy, destination, apply=True)
    store = opened(destination)
    study = next(
        row
        for row in rows(legacy, "SELECT id, state FROM board_states")
        if "Study A" in row["state"]
    )
    loaded = store.load_scene(store.latest(study["id"]))
    assert loaded["revision"] == 5
    assert loaded["_retired_items"] == ["protocol"]
    assert loaded["_retired_links"] == ["dep"]
    assert loaded["items"][0]["versions"]["kind"] == 1
    assert loaded["threads"][0]["comments"][0]["body"] == "Why"


def test_apply_preserves_operation_receipts_and_change_history(legacy, destination):
    migrate(legacy, destination, apply=True)
    store = opened(destination)
    legacy_changes = rows(legacy, "SELECT * FROM board_changes ORDER BY board_id, revision")
    with store.catalog.read() as db:
        for board_id in {row["board_id"] for row in legacy_changes}:
            stored = [
                json.loads(store.objects.get(row["object"]))
                for row in store.catalog.changes(db, board_id)
            ]
            assert stored == [row for row in legacy_changes if row["board_id"] == board_id]
        creations = [
            (row["scope_id"], row["op_id"], row["fingerprint"], row["result"])
            for row in store.catalog.receipts(db, migration.CREATE_SCOPE)
        ]
        operations = [
            (row["scope_id"], row["op_id"], row["fingerprint"])
            for row in store.catalog.receipts(db, migration.OPERATION_SCOPE)
        ]
    assert sorted(creations) == sorted(
        (row["board_id"], row["op_id"], row["fingerprint"], row["review_id"])
        for row in rows(legacy, "SELECT * FROM board_review_creation")
    )
    assert sorted(operations) == sorted(
        (row["review_id"], row["op_id"], row["fingerprint"])
        for row in rows(legacy, "SELECT * FROM board_review_receipt")
    )


def test_apply_preserves_review_digests_events_approvals_and_exports(legacy, destination):
    migrate(legacy, destination, apply=True)
    store = opened(destination)
    with store.catalog.read() as db:
        refs = store.catalog.list_refs(db, "review:")
    assert len(refs) == 2
    states = []
    for row in rows(legacy, "SELECT id, state FROM board_review"):
        expected = json.loads(row["state"])
        manifest = json.loads(store.objects.get(refs[f"review:{row['id']}"]))
        stored = json.loads(store.objects.get(manifest["parts"]["state"]["digest"]))
        assert stored == expected
        assert stored["digest"] == expected["digest"]
        assert legacy_digest(stored["snapshot"]) == stored["digest"]
        assert _public_export(stored) == _public_export(expected)
        states.append(stored)
    assert all(state["events"] for state in states)
    assert [len(state["approvals"]) for state in states] == [1, 0]
    assert [len(state["blockers"]) for state in states] == [0, 1]


def test_apply_never_touches_the_source(legacy, destination):
    before = legacy.read_bytes()
    migrate(legacy, destination, apply=True)
    assert legacy.read_bytes() == before
    board_ids = [row["id"] for row in rows(legacy, "SELECT id FROM board_states")]
    assert len(BoardStore(legacy).list_boards()) == 2
    assert (
        len(
            ReviewStore(legacy).list_reviews(board_ids[0])
            + ReviewStore(legacy).list_reviews(board_ids[1])
        )
        == 2
    )


def test_apply_marks_the_destination_complete(legacy, destination):
    report = migrate(legacy, destination, apply=True)
    marker = json.loads((destination / migration.MARKER).read_text())
    assert marker["status"] == "applied" and marker["source_digest"] == report.source_digest
    with opened(destination).catalog.read() as db:
        assert opened(destination).catalog.cursor(db, migration.CURSOR) == report.source_digest


def test_apply_refuses_a_destination_that_is_not_new(legacy, destination):
    destination.mkdir(parents=True)
    (destination / "occupied").write_text("x")
    with pytest.raises(MigrationError, match="not an empty directory"):
        migrate(legacy, destination, apply=True)
    assert legacy.read_bytes()


def test_a_source_that_is_not_a_database_is_refused(tmp_path, destination):
    source = tmp_path / "broken.sqlite3"
    source.write_bytes(b"this is not a SQLite database")
    with pytest.raises(MigrationError, match="Cannot read legacy database"):
        migrate(source, destination, apply=True)
    assert not destination.exists()


def test_a_missing_source_is_refused(tmp_path, destination):
    with pytest.raises(MigrationError, match="not found"):
        migrate(tmp_path / "absent.sqlite3", destination, apply=True)


def test_a_corrupt_source_row_fails_the_migration_without_writing(legacy, destination):
    with closing(sqlite3.connect(legacy)) as db, db:
        db.execute(
            "UPDATE board_states SET state = '[]' WHERE id = (SELECT MIN(id) FROM board_states)"
        )
        db.execute(
            "UPDATE board_review SET state = '{not json'"
            " WHERE id = (SELECT MIN(id) FROM board_review)"
        )
    report = migrate(legacy, destination, apply=True)
    assert report.status == "failed" and not report.verified
    assert any("state is not a board" in failure for failure in report.failures)
    assert any("state is not JSON" in failure for failure in report.failures)
    assert not destination.exists()
    assert not (destination / migration.MARKER).exists()


def test_a_review_digest_that_does_not_match_its_snapshot_fails(legacy, destination):
    with closing(sqlite3.connect(legacy)) as db, db:
        row = db.execute("SELECT id, state FROM board_review LIMIT 1").fetchone()
        state = json.loads(row[1])
        state["snapshot"]["title"] = "drifted after pinning"
        db.execute("UPDATE board_review SET state = ? WHERE id = ?", (json.dumps(state), row[0]))
    report = migrate(legacy, destination, apply=True)
    assert report.status == "failed"
    assert any("stored digest does not match" in failure for failure in report.failures)
    assert not destination.exists()


def test_a_damaged_destination_fails_verification_and_is_not_marked_complete(
    legacy, destination, monkeypatch
):
    original = migration._write

    def damaging(legacy_data, plan, store):
        original(legacy_data, plan, store)
        store.objects.path_for(next(iter(plan.objects))).write_bytes(b"tampered")

    monkeypatch.setattr(migration, "_write", damaging)
    report = migrate(legacy, destination, apply=True)
    assert report.status == "failed" and not report.verified
    assert report.failures
    assert not (destination / migration.MARKER).exists()


def test_an_interrupted_apply_leaves_the_source_usable(legacy, destination, tmp_path, monkeypatch):
    before = legacy.read_bytes()
    calls = {"count": 0}
    original = FilesystemObjectStore.put_if_absent

    def interrupted(self, data):
        calls["count"] += 1
        if calls["count"] == 3:
            raise OSError("interrupted")
        return original(self, data)

    monkeypatch.setattr(FilesystemObjectStore, "put_if_absent", interrupted)
    with pytest.raises(OSError, match="interrupted"):
        migrate(legacy, destination, apply=True)
    monkeypatch.undo()

    assert legacy.read_bytes() == before
    assert not (destination / migration.MARKER).exists()
    assert len(BoardStore(legacy).list_boards()) == 2
    with pytest.raises(MigrationError, match="not an empty directory"):
        migrate(legacy, destination, apply=True)

    retried = migrate(legacy, tmp_path / "store-2", apply=True)
    assert retried.status == "applied" and retried.verified


def test_a_source_without_legacy_tables_migrates_to_an_empty_store(tmp_path, destination):
    source = tmp_path / "empty.sqlite3"
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("CREATE TABLE unrelated (id INTEGER)")
    report = migrate(source, destination, apply=True)
    assert report.status == "applied"
    assert report.counts["boards"] == 0 and report.counts["objects"] == 0
    assert (destination / migration.MARKER).exists()


def test_the_entry_point_reports_through_exit_codes(legacy, destination, tmp_path, capsys):
    assert migration.main(["--source", str(legacy), "--destination", str(destination)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "planned"
    assert not destination.exists()
    assert (
        migration.main(["--source", str(legacy), "--destination", str(destination), "--apply"]) == 0
    )
    assert json.loads(capsys.readouterr().out)["status"] == "applied"
    assert (
        migration.main(["--source", str(tmp_path / "absent"), "--destination", str(destination)])
        == 2
    )
    assert "error" in json.loads(capsys.readouterr().err)
