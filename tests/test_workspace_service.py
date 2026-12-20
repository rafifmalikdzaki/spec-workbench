"""WorkspaceService parity with BoardStore over the catalog and object store."""

import copy

import pytest

from spec_workbench.boards import (
    BoardConflict,
    BoardInvalid,
    BoardNotFound,
    BoardStore,
)
from spec_workbench.migration import migrate
from spec_workbench.workspace_service import WorkspaceService

EDITOR = {"id": "Lin", "role": "editor", "verified": True}
COLLABORATOR = {"id": "Ari", "role": "editor", "verified": True}
MEMBER = {"id": "Sam", "role": "member", "verified": True}
OTHER_MEMBER = {"id": "Mo", "role": "member", "verified": True}


def normalized(board):
    """Make two stores comparable despite generated ids and comment timestamps."""
    result = copy.deepcopy(board)
    result["id"] = "board"
    for thread in result.get("threads", []):
        for comment in thread["comments"]:
            comment.pop("created_at", None)
    return result


def normalized_history(history):
    result = copy.deepcopy(history)
    for change in result["changes"]:
        change.pop("created_at", None)
        change.pop("board_id", None)
        if change.get("kind") == "board_rename":
            change["target"] = "board"
    return result


def item(board, item_id):
    return next(entry for entry in board["items"] if entry["id"] == item_id)


@pytest.fixture
def pair(tmp_path):
    legacy = BoardStore(tmp_path / "legacy.sqlite3")
    service = WorkspaceService(tmp_path / "store")
    return legacy, service


def test_parity_operation_sequences_match_board_store(pair):
    legacy, service = pair
    legacy_board = legacy.create_board("Parity Study")
    service_board = service.create_board("Parity Study")
    assert normalized(service_board) == normalized(legacy_board)

    def apply_both(actor, make_operation):
        legacy_before = legacy.get_board(legacy_board["id"])
        service_before = service.get_board(service_board["id"])
        legacy_operation = make_operation(legacy_before)
        service_operation = make_operation(service_before)
        try:
            legacy_result = legacy.apply(legacy_board["id"], actor, legacy_operation)
        except Exception as legacy_error:
            with pytest.raises(type(legacy_error)) as service_error:
                service.apply(service_board["id"], actor, service_operation)
            assert type(service_error.value) is type(legacy_error)
            assert str(service_error.value) == str(legacy_error)
            if hasattr(legacy_error, "current"):
                assert normalized(service_error.value.current) == normalized(legacy_error.current)
            assert normalized(service.get_board(service_board["id"])) == normalized(legacy_before)
            assert normalized(legacy.get_board(legacy_board["id"])) == normalized(legacy_before)
            return None
        service_result = service.apply(service_board["id"], actor, service_operation)
        assert normalized(service_result) == normalized(legacy_result)
        assert normalized(service.get_board(service_board["id"])) == normalized(
            legacy.get_board(legacy_board["id"])
        )
        return legacy_result

    # Member guards reject the same write on both stores and keep the op_id free.
    apply_both(
        MEMBER,
        lambda board: {"op_id": "guarded-add", "kind": "item_add", "item": {"id": "a"}},
    )
    apply_both(
        EDITOR,
        lambda board: {
            "op_id": "guarded-add",
            "kind": "item_add",
            "item": {"id": "a", "title": "Alpha", "x": 10, "y": 20},
        },
    )
    apply_both(
        EDITOR,
        lambda board: {
            "op_id": "add-b",
            "kind": "item_add",
            "item": {"id": "b", "kind": "card", "title": "Beta"},
        },
    )

    # Title edit lands, then the stale title edit conflicts identically.
    def title_edit(board):
        return {
            "op_id": "edit-title",
            "kind": "item_edit",
            "item_id": "a",
            "patch": {"title": "Alpha revised"},
            "expected": {"title": item(board, "a")["versions"]["title"]},
        }

    apply_both(EDITOR, title_edit)
    apply_both(
        COLLABORATOR,
        lambda board: {
            "op_id": "edit-title-stale",
            "kind": "item_edit",
            "item_id": "a",
            "patch": {"title": "Lost update"},
            "expected": {"title": 1},
        },
    )

    # Move is a disjoint field edit and lands after the title change.
    apply_both(
        EDITOR,
        lambda board: {
            "op_id": "move-a",
            "kind": "item_edit",
            "item_id": "a",
            "patch": {"x": 200, "y": -5},
            "expected": {
                "x": item(board, "a")["versions"]["x"],
                "y": item(board, "a")["versions"]["y"],
            },
        },
    )

    apply_both(
        EDITOR,
        lambda board: {
            "op_id": "link-ab",
            "kind": "link_add",
            "link": {"id": "a-to-b", "from": "a", "to": "b", "label": "informs"},
        },
    )
    apply_both(
        EDITOR,
        lambda board: {
            "op_id": "link-temp",
            "kind": "link_add",
            "link": {"id": "temp", "from": "b", "to": "a"},
        },
    )
    apply_both(
        EDITOR,
        lambda board: {"op_id": "unlink-temp", "kind": "link_remove", "link_id": "temp"},
    )

    apply_both(
        MEMBER,
        lambda board: {
            "op_id": "open-thread",
            "kind": "thread_add",
            "thread_id": "discussion",
            "item_id": "a",
            "body": "Please describe the control group.",
        },
    )
    apply_both(
        OTHER_MEMBER,
        lambda board: {
            "op_id": "reply-thread",
            "kind": "thread_reply",
            "thread_id": "discussion",
            "comment_id": "reply-1",
            "body": "We will include the prior study.",
        },
    )
    apply_both(
        OTHER_MEMBER,
        lambda board: {
            "op_id": "resolve-wrong-member",
            "kind": "thread_resolve",
            "thread_id": "discussion",
            "resolved": True,
        },
    )
    apply_both(
        MEMBER,
        lambda board: {
            "op_id": "resolve-thread",
            "kind": "thread_resolve",
            "thread_id": "discussion",
            "resolved": True,
        },
    )

    # Board CAS guards rename and removal the same way on both stores.
    apply_both(
        EDITOR,
        lambda board: {
            "op_id": "rename-stale",
            "kind": "board_rename",
            "title": "Stale name",
            "expected_revision": 0,
        },
    )
    apply_both(
        EDITOR,
        lambda board: {
            "op_id": "rename-board",
            "kind": "board_rename",
            "title": "Renamed Parity Study",
            "expected_revision": board["revision"],
        },
    )
    apply_both(
        EDITOR,
        lambda board: {
            "op_id": "remove-stale",
            "kind": "item_remove",
            "item_id": "a",
            "expected_revision": 0,
        },
    )
    apply_both(
        EDITOR,
        lambda board: {
            "op_id": "remove-a",
            "kind": "item_remove",
            "item_id": "a",
            "expected_revision": board["revision"],
        },
    )
    apply_both(
        EDITOR,
        lambda board: {
            "op_id": "recreate-a",
            "kind": "item_add",
            "item": {"id": "a", "title": "Should stay retired"},
        },
    )

    assert normalized_history(service.history(service_board["id"])) == normalized_history(
        legacy.history(legacy_board["id"])
    )
    assert service.list_boards() == [
        {
            "id": service_board["id"],
            "title": "Renamed Parity Study",
            "kind": "study",
            "revision": legacy.get_board(legacy_board["id"])["revision"],
        }
    ]
    with pytest.raises(BoardNotFound):
        service.get_board("missing")


def test_receipt_replay_and_misuse(tmp_path):
    service = WorkspaceService(tmp_path / "store")
    board_id = service.create_board("Receipts")["id"]
    operation = {"op_id": "op-1", "kind": "item_add", "item": {"id": "note", "title": "Note"}}

    first = service.apply(board_id, EDITOR, operation)
    assert first["revision"] == 1
    assert service.apply(board_id, EDITOR, operation) == first

    # A later edit does not rewind when the original receipt replays.
    service.apply(
        board_id,
        EDITOR,
        {
            "op_id": "op-2",
            "kind": "item_add",
            "item": {"id": "other"},
        },
    )
    replayed = service.apply(board_id, EDITOR, operation)
    assert replayed["revision"] == 2
    assert [entry["id"] for entry in replayed["items"]] == ["note", "other"]

    # Demoting the actor role does not break replay of an accepted operation.
    demoted = {**EDITOR, "role": "member"}
    assert service.apply(board_id, demoted, operation) == replayed

    with pytest.raises(BoardConflict, match="already in use"):
        service.apply(board_id, COLLABORATOR, operation)
    with pytest.raises(BoardConflict, match="already in use"):
        service.apply(board_id, EDITOR, {**operation, "item": {"id": "changed"}})
    with pytest.raises(BoardConflict, match="already in use"):
        service.apply(board_id, {**EDITOR, "verified": False}, operation)

    assert [entry["op_id"] for entry in service.changes(board_id, 0)] == ["op-1", "op-2"]

    # A rejected operation leaves no receipt, so its op_id stays available.
    with pytest.raises(BoardInvalid, match="positive"):
        service.apply(
            board_id,
            EDITOR,
            {"op_id": "op-free", "kind": "item_add", "item": {"id": "bad", "width": -1}},
        )
    created = service.apply(
        board_id,
        EDITOR,
        {"op_id": "op-free", "kind": "item_add", "item": {"id": "ok"}},
    )
    assert created["revision"] == 3


def test_two_instances_disjoint_edits_land_and_stale_same_field_conflicts(tmp_path):
    store = tmp_path / "store"
    first = WorkspaceService(store)
    second = WorkspaceService(store)
    board_id = first.create_board("Shared")["id"]
    created = first.apply(
        board_id,
        EDITOR,
        {
            "op_id": "create-item",
            "kind": "item_add",
            "item": {"id": "card", "title": "Initial", "x": 10, "y": 10},
        },
    )
    versions = created["items"][0]["versions"]

    title_result = first.apply(
        board_id,
        EDITOR,
        {
            "op_id": "edit-title",
            "kind": "item_edit",
            "item_id": "card",
            "patch": {"title": "Defined"},
            "expected": {"title": versions["title"]},
        },
    )
    assert title_result["revision"] == 2

    # The second instance reads fresh state inside its transaction, so its
    # disjoint move still lands against the pre-title-edit field versions.
    move_result = second.apply(
        board_id,
        COLLABORATOR,
        {
            "op_id": "move-card",
            "kind": "item_edit",
            "item_id": "card",
            "patch": {"x": 200, "y": -10},
            "expected": {key: versions[key] for key in ("x", "y")},
        },
    )
    assert move_result["revision"] == 3
    current = second.get_board(board_id)["items"][0]
    assert (current["title"], current["x"], current["y"]) == ("Defined", 200, -10)

    with pytest.raises(BoardConflict, match="another edit") as error:
        second.apply(
            board_id,
            COLLABORATOR,
            {
                "op_id": "stale-title",
                "kind": "item_edit",
                "item_id": "card",
                "patch": {"title": "Lost update"},
                "expected": {"title": versions["title"]},
            },
        )
    assert error.value.current == second.get_board(board_id)
    assert first.get_board(board_id) == second.get_board(board_id)


def test_migration_integration_preserves_boards_history_and_retired_ids(tmp_path):
    legacy_path = tmp_path / "legacy.sqlite3"
    legacy = BoardStore(legacy_path)
    master = legacy.create_board("Masterboard", "master")
    study = legacy.create_board("Study A")
    board_id = study["id"]
    legacy.apply(
        board_id,
        EDITOR,
        {"op_id": "op-1", "kind": "item_add", "item": {"id": "cohort", "kind": "card", "x": 40}},
    )
    legacy.apply(
        board_id,
        EDITOR,
        {"op_id": "op-2", "kind": "item_add", "item": {"id": "protocol", "kind": "link"}},
    )
    legacy.apply(
        board_id,
        EDITOR,
        {
            "op_id": "op-3",
            "kind": "link_add",
            "link": {"id": "dep", "from": "cohort", "to": "protocol"},
        },
    )
    legacy.apply(
        board_id,
        MEMBER,
        {
            "op_id": "op-4",
            "kind": "thread_add",
            "thread_id": "t1",
            "item_id": "cohort",
            "body": "Why",
        },
    )
    removed = legacy.apply(
        board_id,
        EDITOR,
        {"op_id": "op-5", "kind": "item_remove", "item_id": "protocol", "expected_revision": 4},
    )
    legacy_history = legacy.history(board_id)

    destination = tmp_path / "store"
    report = migrate(legacy_path, destination, apply=True)
    assert report.status == "applied" and report.verified

    service = WorkspaceService(destination)
    assert service.get_board(board_id) == removed
    assert service.get_board(master["id"]) == master
    assert service.history(board_id) == legacy_history
    assert {entry["id"] for entry in service.list_boards()} == {master["id"], board_id}

    # Retired ids survived the move, so recreating the removed item conflicts.
    with pytest.raises(BoardConflict, match="already been used"):
        service.apply(
            board_id,
            EDITOR,
            {
                "op_id": "op-after-migration-recreate",
                "kind": "item_add",
                "item": {"id": "protocol"},
            },
        )

    # A migrated receipt still replays instead of applying twice.
    assert (
        service.apply(
            board_id,
            EDITOR,
            {
                "op_id": "op-1",
                "kind": "item_add",
                "item": {"id": "cohort", "kind": "card", "x": 40},
            },
        )
        == removed
    )

    # New work lands on the migrated board and extends the migrated history.
    after = service.apply(
        board_id,
        EDITOR,
        {"op_id": "op-6", "kind": "item_add", "item": {"id": "analysis", "title": "Analysis"}},
    )
    assert after["revision"] == removed["revision"] + 1
    history = service.history(board_id)
    assert history["revision"] == after["revision"]
    assert [entry["op_id"] for entry in history["changes"]] == [
        "op-1",
        "op-2",
        "op-3",
        "op-4",
        "op-5",
        "op-6",
    ]
    with pytest.raises(BoardConflict, match="already in use"):
        service.apply(
            board_id,
            EDITOR,
            {"op_id": "op-1", "kind": "item_add", "item": {"id": "impostor"}},
        )


def test_batch_rollback_leaves_state_and_receipts_untouched(tmp_path):
    service = WorkspaceService(tmp_path / "store")
    board_id = service.create_board("Batch")["id"]
    service.apply(
        board_id,
        EDITOR,
        {"op_id": "base", "kind": "item_add", "item": {"id": "base"}},
    )
    before = service.get_board(board_id)

    operations = [
        {"op_id": "batch-note", "kind": "item_add", "item": {"id": "note"}},
        {"op_id": "batch-duplicate", "kind": "item_add", "item": {"id": "note"}},
        {"op_id": "batch-later", "kind": "item_add", "item": {"id": "later"}},
    ]
    with pytest.raises(BoardConflict, match="already been used") as error:
        service.apply_batch(board_id, EDITOR, operations)
    assert error.value.current == before
    assert service.get_board(board_id) == before
    assert [entry["op_id"] for entry in service.changes(board_id, 0)] == ["base"]

    # Receipts rolled back too, so the first batch op_id applies for real now.
    applied = service.apply(board_id, EDITOR, operations[0])
    assert applied["revision"] == before["revision"] + 1
    assert [entry["id"] for entry in applied["items"]] == ["base", "note"]

    # A clean batch commits as one unit and replays idempotently.
    batch = [
        {"op_id": "batch-a", "kind": "item_add", "item": {"id": "a"}},
        {"op_id": "batch-b", "kind": "item_add", "item": {"id": "b"}},
    ]
    committed = service.apply_batch(board_id, EDITOR, batch)
    assert committed["revision"] == applied["revision"] + 2
    assert service.apply_batch(board_id, EDITOR, batch) == committed


def test_master_singleton_export_and_import_demotion(tmp_path):
    service = WorkspaceService(tmp_path / "store")
    master = service.create_board("Masterboard", "master")
    second = service.create_board("Another master", "master")
    assert second == master

    service.apply(
        master["id"],
        EDITOR,
        {
            "op_id": "add-self",
            "kind": "item_add",
            "item": {"id": "self", "kind": "link", "ref": f"board:{master['id']}"},
        },
    )
    member_applied = service.apply(
        master["id"],
        MEMBER,
        {
            "op_id": "comment",
            "kind": "thread_add",
            "thread_id": "context",
            "item_id": "self",
            "body": "Supporting evidence here.",
        },
    )
    exported = service.export_board(master["id"])
    assert exported == member_applied

    imported = service.import_board(exported)
    assert imported["id"] != master["id"]
    assert imported["kind"] == "study"
    assert imported["revision"] == 0
    assert imported["items"][0]["ref"] == f"board:{imported['id']}"
    assert set(imported["items"][0]["versions"].values()) == {0}
    assert imported["threads"][0]["comments"][0]["actor"] == {**MEMBER, "verified": False}
    assert service.changes(imported["id"], 0) == []

    # The envelope form exported by the workspace layer imports the same way.
    via_envelope = service.import_board({"schema": 1, "board": exported})
    assert via_envelope["kind"] == "study"
    assert via_envelope["title"] == imported["title"]
