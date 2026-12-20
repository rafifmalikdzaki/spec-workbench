"""Workspace snapshots: capture, listing, immutability, and the store CLI."""

import json
import sys

import pytest

from spec_workbench import cli
from spec_workbench.boards import BoardStore
from spec_workbench.migration import migrate
from spec_workbench.versioning import (
    SnapshotCorrupted,
    SnapshotNotFound,
    StoreVersioning,
)
from spec_workbench.workspace_service import WorkspaceService

EDITOR = {"id": "Lin", "role": "editor", "verified": True}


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


def _two_board_store(tmp_path):
    store = tmp_path / "store"
    service = WorkspaceService(store)
    first = service.create_board("Alpha study")
    second = service.create_board("Beta study")
    _add_item(service, first["id"], "op-1", "cohort")
    return store, service, first, second


def _run(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["spec", *argv])
    return cli.main()


def test_snapshots_are_immutable_and_latest_moves(tmp_path):
    store, service, first, second = _two_board_store(tmp_path)
    versioning = StoreVersioning(store)

    first_snap = versioning.snapshot("first cut", "Lin")
    first_heads = dict(first_snap["boards"])
    assert first_snap["board_count"] == 2
    assert first_heads[first["id"]] == service.scenes.latest(first["id"])
    assert first_heads[second["id"]] == service.scenes.latest(second["id"])

    _add_item(service, first["id"], "op-2", "protocol")
    second_snap = versioning.snapshot("second cut", "Ari")
    assert second_snap["digest"] != first_snap["digest"]
    assert second_snap["boards"][first["id"]] != first_heads[first["id"]]
    assert second_snap["boards"][second["id"]] == first_heads[second["id"]]

    listed = versioning.list_snapshots()
    assert [item["message"] for item in listed] == ["first cut", "second cut"]
    assert [item["actor"] for item in listed] == ["Lin", "Ari"]
    assert [item["digest"] for item in listed] == [first_snap["digest"], second_snap["digest"]]
    assert [item["board_count"] for item in listed] == [2, 2]
    assert all(item["created_at"] for item in listed)

    shown_first = versioning.show_snapshot(first_snap["digest"])
    assert shown_first["boards"] == first_heads
    assert shown_first["message"] == "first cut"
    assert shown_first["board_count"] == 2
    heads = {head["id"]: head for head in shown_first["board_heads"]}
    assert heads[first["id"]]["revision"] == 1
    assert heads[first["id"]]["title"] == "Alpha study"
    assert heads[first["id"]]["digest"] == first_heads[first["id"]]
    assert service.get_board(first["id"])["revision"] == 2

    shown_second = versioning.show_snapshot(second_snap["digest"])
    second_heads = {head["id"]: head for head in shown_second["board_heads"]}
    assert second_heads[first["id"]]["revision"] == 2

    with versioning.catalog.read() as db:
        assert versioning.catalog.ref(db, "snapshots/latest") == second_snap["digest"]
        assert versioning.catalog.snapshot_kind(db, first_snap["digest"]) == "workspace-snapshot"
        parts = versioning.catalog.snapshot_parts(db, first_snap["digest"])
        assert parts["manifest"] == first_snap["digest"]
        for digest in parts.values():
            row = db.execute("SELECT digest FROM objects WHERE digest = ?", (digest,)).fetchone()
            assert row is not None
        for board_id, digest in first_heads.items():
            assert parts[board_id] == digest

    for digest in list(first_heads.values()) + list(second_snap["boards"].values()):
        assert versioning.scenes.verify(digest) == []


def test_empty_store_snapshot_records_zero_boards(tmp_path):
    store = tmp_path / "empty"
    WorkspaceService(store)
    versioning = StoreVersioning(store)

    snap = versioning.snapshot("nothing yet", "Lin")
    assert snap["board_count"] == 0
    assert snap["boards"] == {}

    listed = versioning.list_snapshots()
    assert len(listed) == 1
    assert listed[0]["board_count"] == 0
    assert listed[0]["digest"] == snap["digest"]

    shown = versioning.show_snapshot(snap["digest"])
    assert shown["board_heads"] == []
    assert shown["boards"] == {}


def test_snapshot_of_migrated_legacy_store_lists_migrated_boards(tmp_path):
    legacy_path = tmp_path / "legacy.sqlite3"
    legacy = BoardStore(legacy_path)
    master = legacy.create_board("Masterboard", "master")
    study = legacy.create_board("Study A")
    legacy.apply(
        study["id"],
        EDITOR,
        {"op_id": "op-1", "kind": "item_add", "item": {"id": "cohort", "kind": "card"}},
    )

    destination = tmp_path / "store"
    report = migrate(legacy_path, destination, apply=True)
    assert report.status == "applied" and report.verified

    versioning = StoreVersioning(destination)
    snap = versioning.snapshot("after migration", "Lin")
    assert snap["board_count"] == 2
    assert set(snap["boards"]) == {master["id"], study["id"]}

    shown = versioning.show_snapshot(snap["digest"])
    assert {head["id"]: head["title"] for head in shown["board_heads"]} == {
        master["id"]: "Masterboard",
        study["id"]: "Study A",
    }
    assert [item["digest"] for item in versioning.list_snapshots()] == [snap["digest"]]


def test_unknown_and_corrupt_snapshots_raise_typed_errors(tmp_path):
    store, _service, _first, _second = _two_board_store(tmp_path)
    versioning = StoreVersioning(store)
    snap = versioning.snapshot("first cut", "Lin")

    with pytest.raises(SnapshotNotFound):
        versioning.show_snapshot("0" * 64)
    with pytest.raises(SnapshotNotFound):
        versioning.show_snapshot("not-a-digest")

    versioning.objects.path_for(snap["digest"]).write_bytes(b"tampered")
    with pytest.raises(SnapshotCorrupted):
        versioning.show_snapshot(snap["digest"])
    with pytest.raises(SnapshotCorrupted):
        versioning.list_snapshots()


def test_cli_snapshot_log_and_show_round_trip(tmp_path, monkeypatch, capsys):
    store, service, first, _second = _two_board_store(tmp_path)

    code = _run(
        monkeypatch,
        "store",
        "snapshot",
        "--to",
        str(store),
        "-m",
        "first cut",
        "--actor",
        "Lin",
        "--json",
    )
    assert code == 0
    first_payload = json.loads(capsys.readouterr().out)
    assert first_payload["board_count"] == 2
    assert first_payload["message"] == "first cut"
    assert first_payload["actor"] == "Lin"
    assert first_payload["created_at"]
    first_digest = first_payload["digest"]
    first_scene = first_payload["boards"][first["id"]]

    _add_item(service, first["id"], "op-2", "protocol")
    code = _run(
        monkeypatch,
        "store",
        "snapshot",
        "--to",
        str(store),
        "--message",
        "second cut",
        "--actor",
        "Ari",
        "--json",
    )
    assert code == 0
    second_payload = json.loads(capsys.readouterr().out)
    second_digest = second_payload["digest"]
    assert second_digest != first_digest

    code = _run(monkeypatch, "store", "log", "--to", str(store), "--json")
    assert code == 0
    logged = json.loads(capsys.readouterr().out)
    assert [item["message"] for item in logged["snapshots"]] == ["second cut", "first cut"]
    assert [item["actor"] for item in logged["snapshots"]] == ["Ari", "Lin"]
    assert logged["snapshots"][0]["digest"] == second_digest
    assert logged["snapshots"][1]["board_count"] == 2

    code = _run(monkeypatch, "store", "log", "--to", str(store), "--limit", "1", "--json")
    assert code == 0
    limited = json.loads(capsys.readouterr().out)
    assert [item["digest"] for item in limited["snapshots"]] == [second_digest]

    code = _run(monkeypatch, "store", "show", "--to", str(store), first_digest, "--json")
    assert code == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["digest"] == first_digest
    assert shown["boards"][first["id"]] == first_scene
    assert {head["id"]: head["revision"] for head in shown["board_heads"]}[first["id"]] == 1

    code = _run(monkeypatch, "store", "show", "--to", str(store), first_digest, "--human")
    assert code == 0
    human = capsys.readouterr().out
    assert first_digest[:12] in human
    assert "first cut" in human

    code = _run(monkeypatch, "store", "log", "--to", str(store), "--human")
    assert code == 0
    human_log = capsys.readouterr().out
    assert human_log.index("second cut") < human_log.index("first cut")


def test_cli_unknown_digest_and_missing_store_exit_2_without_traceback(
    tmp_path, monkeypatch, capsys
):
    store, _service, _first, _second = _two_board_store(tmp_path)
    versioning = StoreVersioning(store)
    versioning.snapshot("first cut", "Lin")

    code = _run(monkeypatch, "store", "show", "--to", str(store), "0" * 64, "--json")
    captured = capsys.readouterr()
    assert code == 2
    assert "Traceback" not in captured.out + captured.err
    assert json.loads(captured.out)["error"]

    missing = tmp_path / "missing-store"
    code = _run(monkeypatch, "store", "snapshot", "--to", str(missing), "-m", "nope", "--json")
    captured = capsys.readouterr()
    assert code == 2
    assert "Traceback" not in captured.out + captured.err
    assert "Store not found" in json.loads(captured.out)["error"]
    assert not missing.exists()

    code = _run(monkeypatch, "store", "log", "--to", str(missing), "--json")
    captured = capsys.readouterr()
    assert code == 2
    assert "Traceback" not in captured.out + captured.err


def test_cli_empty_store_snapshot_works(tmp_path, monkeypatch, capsys):
    store = tmp_path / "empty"
    WorkspaceService(store)

    code = _run(monkeypatch, "store", "snapshot", "--to", str(store), "-m", "start", "--json")
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["board_count"] == 0
    assert payload["boards"] == {}

    code = _run(monkeypatch, "store", "log", "--to", str(store), "--json")
    assert code == 0
    assert json.loads(capsys.readouterr().out)["snapshots"][0]["message"] == "start"


def test_cli_non_tty_output_is_json_without_a_flag(tmp_path, monkeypatch, capsys):
    store, _service, _first, _second = _two_board_store(tmp_path)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    code = _run(monkeypatch, "store", "snapshot", "--to", str(store), "-m", "quiet cut")
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["message"] == "quiet cut"
    assert payload["board_count"] == 2
