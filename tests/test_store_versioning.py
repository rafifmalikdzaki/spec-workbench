"""Workspace snapshots: capture, listing, immutability, and the store CLI."""

import json
import sys
from datetime import UTC, datetime

import pytest

from spec_workbench import cli
from spec_workbench.boards import BoardStore
from spec_workbench.migration import migrate
from spec_workbench.storage.scene_store import canonical_json
from spec_workbench.versioning import (
    SNAPSHOT_KIND,
    BoardNotInSnapshot,
    BranchExists,
    BranchNotFound,
    InvalidBranchName,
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


def _ref(versioning, name):
    with versioning.catalog.read() as db:
        return versioning.catalog.ref(db, name)


def _board_ref(versioning, board_id):
    return _ref(versioning, f"board:{board_id}")


def _item_ids(service, board_id):
    return {item["id"] for item in service.get_board(board_id)["items"]}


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


def test_branch_snapshot_parent_latest_and_branch_fields(tmp_path):
    store, service, first, second = _two_board_store(tmp_path)
    versioning = StoreVersioning(store)

    main_snap = versioning.snapshot("first cut", "Lin")
    assert main_snap["schema"] == 2
    assert main_snap["branch"] == "main"
    assert main_snap["parent"] is None
    assert _ref(versioning, "branches/main") is None

    created = versioning.create_branch("review")
    assert created["name"] == "review"
    assert created["head"] == main_snap["digest"]
    assert created["head_digest"] == main_snap["digest"]
    assert created["is_current"] is False
    assert _ref(versioning, "branches/main") == main_snap["digest"]
    assert _ref(versioning, "branches/review") == main_snap["digest"]

    versioning.switch_branch("review")
    assert versioning.current_branch() == "review"
    _add_item(service, first["id"], "op-2", "protocol")
    review_snap = versioning.snapshot("review cut", "Ari")
    assert review_snap["branch"] == "review"
    assert review_snap["parent"] == main_snap["digest"]
    assert review_snap["boards"][first["id"]] != main_snap["boards"][first["id"]]
    assert review_snap["boards"][second["id"]] == main_snap["boards"][second["id"]]
    assert _ref(versioning, "snapshots/latest") == review_snap["digest"]
    assert _ref(versioning, "branches/review") == review_snap["digest"]
    assert _ref(versioning, "branches/main") == main_snap["digest"]

    listed = {item["message"]: item for item in versioning.list_snapshots()}
    assert listed["first cut"]["branch"] == "main"
    assert listed["first cut"]["parent"] is None
    assert listed["review cut"]["branch"] == "review"
    assert listed["review cut"]["parent"] == main_snap["digest"]

    shown = versioning.show_snapshot(review_snap["digest"])
    assert shown["branch"] == "review"
    assert shown["parent"] == main_snap["digest"]

    branches = {item["name"]: item for item in versioning.list_branches()}
    assert branches["main"]["head"] == main_snap["digest"]
    assert branches["main"]["snapshot_count"] == 1
    assert branches["main"]["is_current"] is False
    assert branches["review"]["head"] == review_snap["digest"]
    assert branches["review"]["snapshot_count"] == 2
    assert branches["review"]["is_current"] is True


def test_switch_back_restores_boards_and_removes_branch_only_boards(tmp_path):
    store, service, first, second = _two_board_store(tmp_path)
    versioning = StoreVersioning(store)
    main_snap = versioning.snapshot("first cut", "Lin")
    versioning.create_branch("review")
    versioning.switch_branch("review")
    _add_item(service, first["id"], "op-2", "protocol")
    third = service.create_board("Gamma study")
    review_snap = versioning.snapshot("review cut", "Ari")
    assert review_snap["board_count"] == 3

    versioning.switch_branch("main")
    assert versioning.current_branch() == "main"
    assert service.get_board(first["id"])["revision"] == 1
    assert "protocol" not in _item_ids(service, first["id"])
    assert _board_ref(versioning, first["id"]) == main_snap["boards"][first["id"]]
    assert _board_ref(versioning, third["id"]) is None
    assert {board["id"] for board in service.list_boards()} == {first["id"], second["id"]}
    assert versioning.objects.get(review_snap["boards"][third["id"]])
    assert versioning.scenes.verify(review_snap["boards"][third["id"]]) == []

    versioning.switch_branch("review")
    assert service.get_board(first["id"])["revision"] == 2
    assert _board_ref(versioning, first["id"]) == review_snap["boards"][first["id"]]
    assert _board_ref(versioning, third["id"]) == review_snap["boards"][third["id"]]

    _add_item(service, first["id"], "op-3", "extra")
    before_ref = _board_ref(versioning, first["id"])
    switched = versioning.switch_branch("review")
    assert switched["previous_branch"] == "review"
    assert switched["current_branch"] == "review"
    assert _board_ref(versioning, first["id"]) == before_ref
    assert service.get_board(first["id"])["revision"] == 3


def test_restore_board_moves_only_that_board_and_next_snapshot_captures_it(tmp_path):
    store, service, first, second = _two_board_store(tmp_path)
    versioning = StoreVersioning(store)
    main_snap = versioning.snapshot("first cut", "Lin")
    versioning.create_branch("review")
    versioning.switch_branch("review")
    _add_item(service, first["id"], "op-2", "protocol")
    review_snap = versioning.snapshot("review cut", "Ari")
    _add_item(service, first["id"], "op-3", "extra")
    _add_item(service, second["id"], "op-second-1", "gamma")
    second_before = _board_ref(versioning, second["id"])
    snapshot_count = len(versioning.list_snapshots())

    restored = versioning.restore_board(first["id"], main_snap["digest"])
    assert restored["board_id"] == first["id"]
    assert restored["snapshot_digest"] == main_snap["digest"]
    assert restored["scene_digest"] == main_snap["boards"][first["id"]]
    assert _board_ref(versioning, first["id"]) == main_snap["boards"][first["id"]]
    assert _board_ref(versioning, second["id"]) == second_before
    assert _ref(versioning, "branches/review") == review_snap["digest"]
    assert _ref(versioning, "snapshots/latest") == review_snap["digest"]
    assert versioning.current_branch() == "review"
    assert len(versioning.list_snapshots()) == snapshot_count
    assert service.get_board(first["id"])["revision"] == 1

    after = versioning.snapshot("after restore", "Lin")
    assert after["branch"] == "review"
    assert after["parent"] == review_snap["digest"]
    assert after["boards"][first["id"]] == main_snap["boards"][first["id"]]
    assert after["boards"][second["id"]] == second_before

    with pytest.raises(BoardNotInSnapshot):
        versioning.restore_board("missing-board", main_snap["digest"])
    with pytest.raises(SnapshotNotFound):
        versioning.restore_board(first["id"], "0" * 64)


def test_schema1_manifest_reads_as_main_with_no_parent(tmp_path):
    store, service, first, second = _two_board_store(tmp_path)
    versioning = StoreVersioning(store)
    boards = {
        first["id"]: service.scenes.latest(first["id"]),
        second["id"]: service.scenes.latest(second["id"]),
    }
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
    sizes = {
        scene_digest: len(versioning.objects.get(scene_digest)) for scene_digest in boards.values()
    }
    with versioning.catalog.transaction() as db:
        versioning.catalog.record_object(db, digest, len(data))
        for scene_digest, size in sizes.items():
            versioning.catalog.record_object(db, scene_digest, size)
        versioning.catalog.record_snapshot(db, digest, SNAPSHOT_KIND, parts)
        versioning.catalog.set_ref(db, "snapshots/latest", digest)

    listed = versioning.list_snapshots()
    assert [item["digest"] for item in listed] == [digest]
    assert listed[0]["schema"] == 1
    assert listed[0]["branch"] == "main"
    assert listed[0]["parent"] is None

    shown = versioning.show_snapshot(digest)
    assert shown["branch"] == "main"
    assert shown["parent"] is None
    assert shown["boards"] == boards
    assert {head["id"]: head["revision"] for head in shown["board_heads"]} == {
        first["id"]: 1,
        second["id"]: 0,
    }

    modern = versioning.snapshot("after legacy", "Lin")
    assert modern["schema"] == 2
    assert modern["branch"] == "main"
    assert modern["parent"] == digest
    assert _ref(versioning, "branches/main") is None
    assert _ref(versioning, "snapshots/latest") == modern["digest"]


def test_branch_create_from_snapshot_and_typed_errors(tmp_path):
    store, service, first, _second = _two_board_store(tmp_path)
    versioning = StoreVersioning(store)
    first_snap = versioning.snapshot("first cut", "Lin")
    _add_item(service, first["id"], "op-2", "protocol")
    second_snap = versioning.snapshot("second cut", "Lin")

    created = versioning.create_branch("review", from_snapshot=first_snap["digest"])
    assert created["head"] == first_snap["digest"]
    assert _ref(versioning, "branches/main") == second_snap["digest"]
    assert _ref(versioning, "branches/review") == first_snap["digest"]

    with pytest.raises(BranchExists):
        versioning.create_branch("review")
    with pytest.raises(BranchExists):
        versioning.create_branch("main")
    for bad_name in ("", ".hidden", "bad/name", "bad\\name", "bad name"):
        with pytest.raises(InvalidBranchName):
            versioning.create_branch(bad_name)
    with pytest.raises(SnapshotNotFound):
        versioning.create_branch("other", from_snapshot="0" * 64)
    with pytest.raises(SnapshotNotFound):
        versioning.create_branch("other", from_snapshot=service.scenes.latest(first["id"]))
    with pytest.raises(BranchNotFound):
        versioning.switch_branch("nope")


def test_branch_created_before_any_snapshot_has_null_head(tmp_path):
    store = tmp_path / "empty"
    WorkspaceService(store)
    versioning = StoreVersioning(store)

    created = versioning.create_branch("draft")
    assert created["head"] is None
    assert created["snapshot_count"] == 0
    branches = {item["name"]: item for item in versioning.list_branches()}
    assert branches["draft"]["head"] is None
    assert branches["main"]["head"] is None

    versioning.switch_branch("draft")
    snap = versioning.snapshot("draft start", "Lin")
    assert snap["branch"] == "draft"
    assert snap["parent"] is None
    assert snap["board_count"] == 0
    assert _ref(versioning, "branches/draft") == snap["digest"]


def test_cli_branch_create_list_switch_and_restore(tmp_path, monkeypatch, capsys):
    store, service, first, second = _two_board_store(tmp_path)
    versioning = StoreVersioning(store)
    main_snap = versioning.snapshot("first cut", "Lin")

    code = _run(
        monkeypatch,
        "store",
        "branch",
        "--to",
        str(store),
        "create",
        "review",
        "--json",
    )
    assert code == 0
    created = json.loads(capsys.readouterr().out)
    assert created["name"] == "review"
    assert created["branch"] == "review"
    assert created["head"] == main_snap["digest"]
    assert created["head_digest"] == main_snap["digest"]
    assert created["is_current"] is False

    code = _run(
        monkeypatch,
        "store",
        "branch",
        "create",
        "alt",
        "--to",
        str(store),
        "--json",
    )
    assert code == 0
    assert json.loads(capsys.readouterr().out)["name"] == "alt"

    code = _run(monkeypatch, "store", "branch", "--to", str(store), "list", "--json")
    assert code == 0
    listed = json.loads(capsys.readouterr().out)
    assert listed["current_branch"] == "main"
    assert [item["name"] for item in listed["branches"]] == ["main", "alt", "review"]

    code = _run(
        monkeypatch,
        "store",
        "branch",
        "--to",
        str(store),
        "switch",
        "review",
        "--json",
    )
    assert code == 0
    switched = json.loads(capsys.readouterr().out)
    assert switched["name"] == "review"
    assert switched["current_branch"] == "review"
    assert switched["previous_branch"] == "main"

    _add_item(service, first["id"], "op-2", "protocol")
    code = _run(
        monkeypatch,
        "store",
        "snapshot",
        "--to",
        str(store),
        "-m",
        "review cut",
        "--json",
    )
    assert code == 0
    review_payload = json.loads(capsys.readouterr().out)
    assert review_payload["branch"] == "review"
    assert review_payload["parent"] == main_snap["digest"]
    assert _ref(versioning, "snapshots/latest") == review_payload["digest"]

    code = _run(
        monkeypatch,
        "store",
        "branch",
        "--to",
        str(store),
        "switch",
        "main",
        "--json",
    )
    assert code == 0
    capsys.readouterr()
    assert service.get_board(first["id"])["revision"] == 1

    _add_item(service, second["id"], "op-second-1", "main-only")
    second_before = _board_ref(versioning, second["id"])
    code = _run(
        monkeypatch,
        "store",
        "restore",
        "--to",
        str(store),
        review_payload["digest"],
        first["id"],
        "--json",
    )
    assert code == 0
    restored = json.loads(capsys.readouterr().out)
    assert restored["board_id"] == first["id"]
    assert restored["snapshot_digest"] == review_payload["digest"]
    assert restored["scene_digest"] == review_payload["boards"][first["id"]]
    assert service.get_board(first["id"])["revision"] == 2
    assert "protocol" in _item_ids(service, first["id"])
    assert _board_ref(versioning, second["id"]) == second_before
    assert "main-only" in _item_ids(service, second["id"])

    code = _run(monkeypatch, "store", "branch", "--to", str(store), "list", "--human")
    assert code == 0
    human = capsys.readouterr().out
    assert "main" in human
    assert "review" in human
    assert "current" in human

    code = _run(
        monkeypatch,
        "store",
        "restore",
        "--to",
        str(store),
        main_snap["digest"],
        first["id"],
        "--human",
    )
    assert code == 0
    assert "Restored board" in capsys.readouterr().out


def test_cli_branch_and_restore_errors_exit_2_without_traceback(tmp_path, monkeypatch, capsys):
    store, _service, first, _second = _two_board_store(tmp_path)
    versioning = StoreVersioning(store)
    main_snap = versioning.snapshot("first cut", "Lin")
    assert (
        _run(
            monkeypatch,
            "store",
            "branch",
            "--to",
            str(store),
            "create",
            "review",
            "--json",
        )
        == 0
    )
    capsys.readouterr()

    cases = [
        ("store", "branch", "--to", str(store), "switch", "nope", "--json"),
        ("store", "branch", "--to", str(store), "create", "review", "--json"),
        ("store", "branch", "--to", str(store), "create", ".bad", "--json"),
        ("store", "branch", "--to", str(store), "create", "bad/name", "--json"),
        (
            "store",
            "branch",
            "--to",
            str(store),
            "create",
            "other",
            "--from",
            "0" * 64,
            "--json",
        ),
        ("store", "restore", "--to", str(store), "0" * 64, first["id"], "--json"),
        (
            "store",
            "restore",
            "--to",
            str(store),
            main_snap["digest"],
            "missing-board",
            "--json",
        ),
    ]
    for argv in cases:
        code = _run(monkeypatch, *argv)
        captured = capsys.readouterr()
        assert code == 2
        assert "Traceback" not in captured.out + captured.err
        assert json.loads(captured.out)["error"]
