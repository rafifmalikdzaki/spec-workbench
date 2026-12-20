"""Local store sync: objects, snapshot rows, and ref moves by ancestry."""

import json
import sys

import pytest

from spec_workbench import cli
from spec_workbench.sync import SyncError, sync_stores
from spec_workbench.versioning import StoreVersioning
from spec_workbench.workspace_service import WorkspaceService

EDITOR = {"id": "Lin", "role": "editor", "verified": True}


def _add_item(service, board_id, op_id, item_id):
    return service.apply(
        board_id,
        EDITOR,
        {"op_id": op_id, "kind": "item_add", "item": {"id": item_id, "kind": "card"}},
    )


def _run(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["spec", *argv])
    return cli.main()


def _refs(service):
    with service.catalog.read() as db:
        return dict(service.catalog.list_refs(db))


def _source_store(tmp_path):
    store = tmp_path / "source"
    service = WorkspaceService(store)
    versioning = StoreVersioning(store)
    board = service.create_board("Alpha study")
    _add_item(service, board["id"], "op-1", "cohort")
    snap = versioning.snapshot("source cut", "Lin")
    return store, service, versioning, board, snap


def test_empty_destination_receives_objects_refs_and_snapshots(tmp_path):
    store, service, versioning, board, snap = _source_store(tmp_path)
    destination = tmp_path / "destination"

    report = sync_stores(str(store), str(destination))

    assert report["objects_copied"] > 0
    assert report.objects_present == 0
    assert report["conflicts"] == []
    assert report["refs_moved"] == len(_refs(service))
    dest_service = WorkspaceService(destination)
    assert _refs(dest_service) == _refs(service)
    assert dest_service.get_board(board["id"])["title"] == "Alpha study"
    assert {item["id"] for item in dest_service.get_board(board["id"])["items"]} == {"cohort"}
    dest_versioning = StoreVersioning(destination)
    assert [item["digest"] for item in dest_versioning.list_snapshots()] == [snap["digest"]]
    with dest_service.catalog.read() as db:
        source_objects = db.execute("SELECT COUNT(*) FROM objects").fetchone()[0]
    with service.catalog.read() as db:
        expected_objects = db.execute("SELECT COUNT(*) FROM objects").fetchone()[0]
    assert source_objects == expected_objects


def test_second_run_is_noop(tmp_path):
    store, _service, _versioning, _board, _snap = _source_store(tmp_path)
    destination = tmp_path / "destination"
    first = sync_stores(str(store), str(destination))

    second = sync_stores(str(store), str(destination))

    assert first["objects_copied"] > 0
    assert second["objects_copied"] == 0
    assert second["refs_moved"] == 0
    assert second["conflicts"] == []
    assert second["objects_present"] == first["objects_copied"]


def test_diverged_ref_conflict_skipped_while_other_refs_move(tmp_path):
    store, service, versioning, board, _snap = _source_store(tmp_path)
    destination = tmp_path / "destination"
    sync_stores(str(store), str(destination))
    dest_service = WorkspaceService(destination)
    dest_versioning = StoreVersioning(destination)

    # Destination advances its own board and snapshot.
    _add_item(dest_service, board["id"], "op-dest", "dest-only")
    dest_snap = dest_versioning.snapshot("dest cut", "Lin")
    dest_latest_before = _refs(dest_service)["snapshots/latest"]

    # Source advances differently and gains a branch ref the destination lacks.
    _add_item(service, board["id"], "op-source", "source-only")
    source_snap = versioning.snapshot("source cut 2", "Lin")
    versioning.create_branch("feature")

    report = sync_stores(str(store), str(destination))

    conflict_refs = {conflict["ref"] for conflict in report["conflicts"]}
    assert "snapshots/latest" in conflict_refs
    latest_conflict = next(
        conflict for conflict in report["conflicts"] if conflict["ref"] == "snapshots/latest"
    )
    assert latest_conflict["destination"] == dest_snap["digest"]
    assert latest_conflict["source"] == source_snap["digest"]
    assert _refs(dest_service)["snapshots/latest"] == dest_latest_before
    assert _refs(dest_service)["branches/feature"] == source_snap["digest"]
    assert report["refs_moved"] >= 1
    dest_board = dest_service.get_board(board["id"])
    assert {item["id"] for item in dest_board["items"]} == {"cohort", "dest-only"}


def test_fast_forward_ref_moves_on_later_sync(tmp_path):
    store, service, versioning, board, _snap = _source_store(tmp_path)
    destination = tmp_path / "destination"
    sync_stores(str(store), str(destination))
    dest_service = WorkspaceService(destination)

    _add_item(service, board["id"], "op-2", "protocol")
    source_snap = versioning.snapshot("source cut 2", "Lin")

    report = sync_stores(str(store), str(destination))

    assert report["conflicts"] == []
    assert report["refs_moved"] > 0
    assert _refs(dest_service)["snapshots/latest"] == source_snap["digest"]
    assert {item["id"] for item in dest_service.get_board(board["id"])["items"]} == {
        "cohort",
        "protocol",
    }


def test_same_directory_is_rejected(tmp_path):
    store, _service, _versioning, _board, _snap = _source_store(tmp_path)

    with pytest.raises(SyncError):
        sync_stores(str(store), str(store))


def test_cli_sync_exit_codes(tmp_path, monkeypatch, capsys):
    store, service, _versioning, _board, _snap = _source_store(tmp_path)
    destination = tmp_path / "destination"

    code = _run(
        monkeypatch,
        "store",
        "sync",
        "--from",
        str(store),
        "--to",
        str(destination),
        "--json",
    )
    captured = capsys.readouterr()
    assert code == 0
    payload = json.loads(captured.out)
    assert payload["objects_copied"] > 0
    assert payload["conflicts"] == []

    code = _run(
        monkeypatch,
        "store",
        "sync",
        "--from",
        str(store),
        "--to",
        str(destination),
        "--json",
    )
    captured = capsys.readouterr()
    assert code == 0
    payload = json.loads(captured.out)
    assert payload["objects_copied"] == 0
    assert payload["refs_moved"] == 0

    code = _run(
        monkeypatch,
        "store",
        "sync",
        "--from",
        str(store),
        "--to",
        str(store),
        "--json",
    )
    captured = capsys.readouterr()
    assert code == 2
    assert "Traceback" not in captured.out + captured.err
    assert json.loads(captured.out)["error"]

    dest_service = WorkspaceService(destination)
    assert _refs(dest_service) == _refs(service)


def test_cli_sync_conflicts_exit_2(tmp_path, monkeypatch, capsys):
    store, service, versioning, board, _snap = _source_store(tmp_path)
    destination = tmp_path / "destination"
    sync_stores(str(store), str(destination))
    dest_service = WorkspaceService(destination)
    dest_versioning = StoreVersioning(destination)
    _add_item(dest_service, board["id"], "op-dest", "dest-only")
    dest_versioning.snapshot("dest cut", "Lin")
    _add_item(service, board["id"], "op-source", "source-only")
    versioning.snapshot("source cut 2", "Lin")

    code = _run(
        monkeypatch,
        "store",
        "sync",
        "--from",
        str(store),
        "--to",
        str(destination),
        "--json",
    )

    captured = capsys.readouterr()
    assert code == 2
    assert "Traceback" not in captured.out + captured.err
    payload = json.loads(captured.out)
    assert payload["conflicts"]
    assert {conflict["ref"] for conflict in payload["conflicts"]} >= {"snapshots/latest"}
