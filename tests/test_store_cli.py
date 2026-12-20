"""CLI wiring for the offline store migration: dry-run, apply, and verify."""

import hashlib
import json
import os
import sys
import time

import pytest

from spec_workbench import cli
from spec_workbench.board_reviews import ReviewStore
from spec_workbench.boards import BoardStore
from spec_workbench.storage.object_store import FilesystemObjectStore

EDITOR = {"id": "Lin", "role": "editor", "verified": True}
REVIEWER = {"id": "reviewer", "role": "member", "verified": True}


def _review_payload(op_id):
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
    }


@pytest.fixture
def legacy(tmp_path):
    path = tmp_path / "legacy" / "boards.sqlite3"
    boards = BoardStore(path)
    reviews = ReviewStore(path)
    boards.create_board("Masterboard", "master")
    study = boards.create_board("Study A")
    add_cohort = {"op_id": "op-1", "kind": "item_add", "item": {"id": "cohort", "kind": "card"}}
    boards.apply(study["id"], EDITOR, add_cohort)
    replayed = boards.apply(study["id"], EDITOR, dict(add_cohort))
    assert replayed["revision"] == 1
    boards.apply(
        study["id"],
        EDITOR,
        {"op_id": "op-2", "kind": "item_add", "item": {"id": "protocol", "kind": "link"}},
    )
    payload = _review_payload("create-1")
    created = reviews.create_review(boards.get_board(study["id"]), EDITOR, payload)
    replay_created = reviews.create_review(
        boards.get_board(study["id"]), EDITOR, _review_payload("create-1")
    )
    assert replay_created["id"] == created["id"]
    comment = {
        "kind": "comment",
        "op_id": "rc-1",
        "body": "Clear.",
        "item_id": "cohort",
    }
    commented = reviews.apply(created["id"], REVIEWER, comment)
    replayed_comment = reviews.apply(created["id"], REVIEWER, dict(comment))
    assert replayed_comment["revision"] == commented["revision"]
    return path


@pytest.fixture
def destination(tmp_path):
    return tmp_path / "store"


def _run(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["spec", *argv])
    return cli.main()


def _apply(monkeypatch, capsys, legacy, destination):
    assert (
        _run(
            monkeypatch,
            "store",
            "migrate",
            "--from",
            str(legacy),
            "--to",
            str(destination),
        )
        == 0
    )
    capsys.readouterr()


def _hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_store_migrate_dry_run_reports_counts_and_writes_nothing(
    tmp_path, legacy, destination, monkeypatch, capsys
):
    before = _hash(legacy)
    code = _run(
        monkeypatch,
        "--root",
        str(tmp_path / "not-a-repo"),
        "store",
        "migrate",
        "--from",
        str(legacy),
        "--to",
        str(destination),
        "--dry-run",
        "--human",
    )
    out = capsys.readouterr().out
    assert code == 0
    assert "planned" in out
    assert "boards=2" in out
    assert "changes=2" in out
    assert "reviews=1" in out
    assert "creation_receipts=1" in out
    assert "review_receipts=1" in out
    assert not destination.exists()
    assert _hash(legacy) == before


def test_store_migrate_apply_writes_store_and_rerun_refuses_occupied_destination(
    legacy, destination, monkeypatch, capsys
):
    _apply(monkeypatch, capsys, legacy, destination)
    assert (destination / "MIGRATION.json").exists()
    assert (destination / "catalog.sqlite3").is_file()
    assert list(destination.glob("objects/sha256/*/*"))
    marker = json.loads((destination / "MIGRATION.json").read_text())
    assert marker["status"] == "applied"
    before = {
        str(path.relative_to(destination)): path.read_bytes()
        for path in sorted(destination.rglob("*"))
        if path.is_file()
    }
    code = _run(
        monkeypatch,
        "store",
        "migrate",
        "--from",
        str(legacy),
        "--to",
        str(destination),
    )
    out = capsys.readouterr()
    assert code == 2
    assert "Traceback" not in out.out + out.err
    after = {
        str(path.relative_to(destination)): path.read_bytes()
        for path in sorted(destination.rglob("*"))
        if path.is_file()
    }
    assert after == before


def test_store_verify_passes_on_an_applied_destination(legacy, destination, monkeypatch, capsys):
    _apply(monkeypatch, capsys, legacy, destination)
    code = _run(monkeypatch, "store", "verify", "--to", str(destination), "--human")
    out = capsys.readouterr().out
    assert code == 0
    assert "verified" in out
    assert str(destination) in out


def test_store_verify_fails_after_an_object_file_is_deleted(
    legacy, destination, monkeypatch, capsys
):
    _apply(monkeypatch, capsys, legacy, destination)
    object_file = sorted(destination.glob("objects/sha256/*/*"))[0]
    object_file.unlink()
    code = _run(monkeypatch, "store", "verify", "--store", str(destination), "--human")
    captured = capsys.readouterr()
    assert code == 1
    assert "failed" in captured.out
    assert "Traceback" not in captured.out + captured.err


def test_store_verify_fails_after_an_object_file_is_corrupted(
    legacy, destination, monkeypatch, capsys
):
    _apply(monkeypatch, capsys, legacy, destination)
    object_file = sorted(destination.glob("objects/sha256/*/*"))[0]
    object_file.write_bytes(b"tampered")
    code = _run(monkeypatch, "store", "verify", "--to", str(destination), "--human")
    captured = capsys.readouterr()
    assert code == 1
    assert "failed" in captured.out
    assert "Traceback" not in captured.out + captured.err


def test_store_verify_rejects_a_non_store_directory(tmp_path, monkeypatch, capsys):
    plain = tmp_path / "plain"
    plain.mkdir()
    code = _run(monkeypatch, "store", "verify", "--to", str(plain), "--human")
    captured = capsys.readouterr()
    assert code == 2
    assert "Not a migrated store" in captured.out
    assert "Traceback" not in captured.out + captured.err
    assert list(plain.iterdir()) == []


def test_store_migrate_missing_source_exits_2(tmp_path, destination, monkeypatch, capsys):
    code = _run(
        monkeypatch,
        "store",
        "migrate",
        "--from",
        str(tmp_path / "absent.sqlite3"),
        "--to",
        str(destination),
        "--human",
    )
    captured = capsys.readouterr()
    assert code == 2
    assert "not found" in captured.out
    assert "Traceback" not in captured.out + captured.err
    assert not destination.exists()


def test_store_json_output_carries_the_same_counts_as_human_output(
    legacy, destination, monkeypatch, capsys
):
    assert (
        _run(
            monkeypatch,
            "store",
            "migrate",
            "--from",
            str(legacy),
            "--to",
            str(destination),
            "--json",
        )
        == 0
    )
    applied = json.loads(capsys.readouterr().out)
    assert applied["status"] == "applied"
    assert applied["counts"]["boards"] == 2
    assert applied["counts"]["changes"] == 2
    assert applied["counts"]["reviews"] == 1
    assert applied["counts"]["objects"] > 0

    assert _run(monkeypatch, "store", "verify", "--to", str(destination), "--json") == 0
    verified = json.loads(capsys.readouterr().out)
    assert verified["verified"] is True
    assert verified["counts"] == applied["counts"]
    assert verified["destination"] == applied["destination"]


def test_store_non_tty_output_is_json_without_a_flag(legacy, destination, monkeypatch, capsys):
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    code = _run(
        monkeypatch,
        "store",
        "migrate",
        "--from",
        str(legacy),
        "--to",
        str(destination),
        "--dry-run",
    )
    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert payload["status"] == "planned"
    assert payload["counts"]["boards"] == 2


def test_store_source_database_is_unchanged_by_dry_run_and_apply(
    legacy, destination, monkeypatch, capsys
):
    before = _hash(legacy)
    assert (
        _run(
            monkeypatch,
            "store",
            "migrate",
            "--from",
            str(legacy),
            "--to",
            str(destination),
            "--dry-run",
        )
        == 0
    )
    capsys.readouterr()
    assert _hash(legacy) == before
    _apply(monkeypatch, capsys, legacy, destination)
    assert _hash(legacy) == before


def test_store_accepts_board_global_flags_before_the_subcommand(
    tmp_path, legacy, destination, monkeypatch, capsys
):
    board_db = tmp_path / "board.sqlite3"
    code = _run(
        monkeypatch,
        "--root",
        str(tmp_path),
        "--board-db",
        str(board_db),
        "--server",
        "https://example.invalid",
        "store",
        "migrate",
        "--from",
        str(legacy),
        "--to",
        str(destination),
        "--dry-run",
        "--human",
    )
    out = capsys.readouterr().out
    assert code == 0
    assert "planned" in out
    assert not board_db.exists()


def test_store_gc_dry_run_then_collects_only_old_orphans(legacy, destination, monkeypatch, capsys):
    _apply(monkeypatch, capsys, legacy, destination)
    objects = FilesystemObjectStore(destination)
    orphan = objects.put(b"crash orphan")
    fresh = objects.put(b"fresh orphan")
    old = time.time() - 7200
    os.utime(objects.path_for(orphan), (old, old))

    code = _run(
        monkeypatch,
        "--json",
        "store",
        "gc",
        "--to",
        str(destination),
        "--dry-run",
    )
    assert code == 0
    report = json.loads(capsys.readouterr().out)
    assert report["deleted"] == [orphan]
    assert report["kept_recent"] == [fresh]
    assert objects.exists(orphan)

    code = _run(monkeypatch, "--json", "store", "gc", "--to", str(destination))
    assert code == 0
    report = json.loads(capsys.readouterr().out)
    assert report["deleted"] == [orphan]
    assert not objects.exists(orphan)
    assert objects.exists(fresh)
    assert report["referenced"] > 0


def test_store_gc_rejects_a_missing_store(tmp_path, monkeypatch, capsys):
    missing = tmp_path / "no-store"
    code = _run(monkeypatch, "store", "gc", "--to", str(missing))
    assert code == 2
    assert "Not a store directory" in capsys.readouterr().out
    assert not missing.exists()
