from concurrent.futures import ThreadPoolExecutor

import pytest

from spec_workbench.boards import (
    BoardConflict,
    BoardForbidden,
    BoardInvalid,
    BoardNotFound,
    BoardStore,
)

EDITOR = {"id": "Lin", "role": "editor", "verified": True}
COLLABORATOR = {"id": "Ari", "role": "editor", "verified": True}
MEMBER = {"id": "Sam", "role": "member", "verified": True}
OTHER_MEMBER = {"id": "Mo", "role": "member", "verified": True}


@pytest.fixture
def workspace(tmp_path):
    path = tmp_path / "store" / "boards.db"
    return BoardStore(path), BoardStore(path)


def test_committed_boards_reopen_and_master_is_singleton(workspace):
    first, second = workspace
    with ThreadPoolExecutor(max_workers=2) as clients:
        one = clients.submit(first.create_board, "Masterboard", "master")
        two = clients.submit(second.create_board, "Another master", "master")
        master = one.result()
        assert two.result() == master
    study = second.create_board("Researchers")
    assert first.get_board(study["id"]) == study
    assert first.list_boards() == [
        {"id": master["id"], "title": master["title"], "kind": "master", "revision": 0},
        {"id": study["id"], "title": "Researchers", "kind": "study", "revision": 0},
    ]
    assert first.changes(master["id"], 0) == []
    with pytest.raises(BoardNotFound):
        second.get_board("missing")


def create_item(store, board_id, key="example", **fields):
    return store.apply(
        board_id,
        EDITOR,
        {
            "op_id": f"create-{key}",
            "kind": "item_add",
            "item": {"id": key, **fields},
        },
    )


def test_concurrent_different_fields_and_stale_same_field(workspace):
    first, second = workspace
    board_id = first.create_board("Research")["id"]
    board = create_item(first, board_id, title="Initial", x=10)
    field_versions = board["items"][0]["versions"]
    title = {
        "op_id": "title",
        "kind": "item_edit",
        "item_id": "example",
        "patch": {"title": "Defined"},
        "expected": {"title": field_versions["title"]},
    }
    move = {
        "op_id": "move",
        "kind": "item_edit",
        "item_id": "example",
        "patch": {"x": 200, "y": -10},
        "expected": {key: field_versions[key] for key in ("x", "y")},
    }
    with ThreadPoolExecutor(max_workers=2) as clients:
        one = clients.submit(first.apply, board_id, EDITOR, title)
        two = clients.submit(second.apply, board_id, COLLABORATOR, move)
        assert sorted([one.result()["revision"], two.result()["revision"]]) == [2, 3]
    latest = first.get_board(board_id)
    (item,) = latest["items"]
    assert (item["title"], item["x"], item["y"]) == ("Defined", 200, -10)
    stale = {**title, "op_id": "stale", "patch": {"title": "Lost update"}}
    with pytest.raises(BoardConflict, match="another edit") as error:
        second.apply(board_id, COLLABORATOR, stale)
    assert error.value.current == latest
    assert first.get_board(board_id) == latest
    assert {tuple(entry["fields"]) for entry in second.changes(board_id, 1)} == {
        ("title",),
        ("x", "y"),
    }


def test_exact_operation_retries_do_not_repeat_or_rewind(workspace):
    first, second = workspace
    board_id = first.create_board("Research")["id"]
    operation = {"op_id": "new-note", "kind": "item_add", "item": {"id": "note"}}
    with ThreadPoolExecutor(max_workers=2) as clients:
        applications = [
            clients.submit(store.apply, board_id, EDITOR, operation) for store in workspace
        ]
        assert [application.result()["revision"] for application in applications] == [1, 1]
    create_item(first, board_id)
    assert second.apply(board_id, EDITOR, operation)["revision"] == 2
    with pytest.raises(BoardConflict, match="already in use"):
        second.apply(board_id, COLLABORATOR, operation)
    with pytest.raises(BoardConflict, match="already in use"):
        second.apply(board_id, EDITOR, {**operation, "item": {"id": "new-item"}})
    audit = first.changes(board_id, 0)
    assert [entry["op_id"] for entry in audit] == ["new-note", "create-example"]
    assert [entry["actor"] for entry in audit] == [EDITOR, EDITOR]


def test_invalid_multi_field_patch_is_atomic(workspace):
    first, second = workspace
    board_id = first.create_board("Research")["id"]
    before = create_item(first, board_id, title="Initial")
    with pytest.raises(BoardInvalid, match="positive"):
        second.apply(
            board_id,
            EDITOR,
            {
                "op_id": "atomic",
                "kind": "item_edit",
                "item_id": "example",
                "patch": {"title": "Do not save this change", "width": -1},
                "expected": {"title": 1, "width": 1},
            },
        )
    assert first.get_board(board_id) == before
    assert first.changes(board_id, 1) == []


def test_members_can_discuss_and_history_survives_item_removal(workspace):
    first, second = workspace
    board_id = first.create_board("Research")["id"]
    with pytest.raises(BoardForbidden):
        first.apply(
            board_id,
            MEMBER,
            {
                "op_id": "member-add",
                "kind": "item_add",
                "item": {"id": "item"},
            },
        )
    create_item(first, board_id, "source")
    create_item(first, board_id, "target")
    first.apply(
        board_id,
        EDITOR,
        {
            "op_id": "connect",
            "kind": "link_add",
            "link": {"id": "related", "from": "source", "to": "target", "label": "informs"},
        },
    )
    first.apply(
        board_id,
        MEMBER,
        {
            "op_id": "critique",
            "kind": "thread_add",
            "thread_id": "discussion",
            "item_id": "source",
            "body": "Please describe the control group.",
        },
    )
    second.apply(
        board_id,
        OTHER_MEMBER,
        {
            "op_id": "reply",
            "kind": "thread_reply",
            "thread_id": "discussion",
            "comment_id": "reply-a",
            "body": "We will include the prior study.",
        },
    )
    resolve = {
        "op_id": "resolve",
        "kind": "thread_resolve",
        "thread_id": "discussion",
        "resolved": True,
    }
    with pytest.raises(BoardForbidden):
        first.apply(board_id, OTHER_MEMBER, resolve)
    finished = second.apply(board_id, MEMBER, resolve)
    remove = {"op_id": "remove", "kind": "item_remove", "item_id": "source", "expected_revision": 2}
    with pytest.raises(BoardConflict, match="board changed"):
        first.apply(board_id, EDITOR, remove)
    final = first.apply(board_id, EDITOR, {**remove, "expected_revision": finished["revision"]})
    assert final["links"] == []
    assert [item["id"] for item in final["items"]] == ["target"]
    (thread,) = final["threads"]
    assert thread["item_id"] == "source"
    assert thread["resolved"] is True
    assert [comment["actor"] for comment in thread["comments"]] == [MEMBER, OTHER_MEMBER]
    with pytest.raises(BoardConflict, match="already been used"):
        first.apply(
            board_id,
            EDITOR,
            {
                "op_id": "recreate",
                "kind": "item_add",
                "item": {"id": "source"},
            },
        )


def test_import_master_as_study_restores_content_without_authority(workspace):
    first, second = workspace
    source = first.create_board("Masterboard", "master")
    board_id = source["id"]
    create_item(first, board_id, "self", kind="link", ref=f"board:{board_id}")
    create_item(first, board_id, "next", ref="board:external")
    first.apply(
        board_id,
        EDITOR,
        {
            "op_id": "connect",
            "kind": "link_add",
            "link": {"id": "ref", "from": "self", "to": "next"},
        },
    )
    snapshot = first.apply(
        board_id,
        MEMBER,
        {
            "op_id": "comment",
            "kind": "thread_add",
            "thread_id": "context",
            "item_id": "self",
            "body": "Supporting evidence here.",
        },
    )
    imported = second.import_board({**snapshot, "approvals": [{"verified": True}]})
    assert imported["id"] != source["id"]
    assert imported["kind"] == "study"
    assert imported["revision"] == 0
    assert "approvals" not in imported
    assert imported["links"] == snapshot["links"]
    assert imported["items"][0]["ref"] == f"board:{imported['id']}"
    assert imported["items"][1]["ref"] == "board:external"
    assert set(imported["items"][0]["versions"].values()) == {0}

    (thread,) = imported["threads"]
    assert thread["item_id"] == "self"
    assert thread["comments"][0]["actor"] == {**MEMBER, "verified": False}
    assert second.changes(imported["id"], 0) == []
    with pytest.raises(BoardForbidden):
        second.apply(
            imported["id"],
            MEMBER,
            {
                "op_id": "protected-origin",
                "kind": "thread_resolve",
                "thread_id": "context",
                "resolved": True,
            },
        )


def test_apply_batch_rolls_back_on_conflict(workspace):
    first, second = workspace
    board_id = first.create_board("Research")["id"]
    operations = [
        {"op_id": "batch-note", "kind": "item_add", "item": {"id": "note"}},
        {"op_id": "batch-duplicate", "kind": "item_add", "item": {"id": "note"}},
    ]

    with pytest.raises(BoardConflict, match="already been used") as error:
        first.apply_batch(board_id, EDITOR, operations)

    assert error.value.current["revision"] == 0
    assert error.value.current["items"] == []
    assert second.get_board(board_id)["revision"] == 0
    assert second.get_board(board_id)["items"] == []
    assert second.changes(board_id, 0) == []


def test_apply_batch_retry_is_idempotent(workspace):
    first, second = workspace
    board_id = first.create_board("Research")["id"]
    operations = [{"op_id": "batch-note", "kind": "item_add", "item": {"id": "note"}}]

    applied = first.apply_batch(board_id, EDITOR, operations)
    assert second.apply_batch(board_id, EDITOR, operations) == applied
    assert applied["revision"] == 1
    assert [entry["op_id"] for entry in second.changes(board_id, 0)] == ["batch-note"]


def test_apply_batch_is_invisible_until_commit(workspace, monkeypatch):
    from threading import Event

    first, second = workspace
    board_id = first.create_board("Research")["id"]
    entered = Event()
    release = Event()
    original = BoardStore._apply_locked

    def paused_apply(store, db, board, actor, operation):
        board = original(store, db, board, actor, operation)
        if operation["op_id"] == "batch-second":
            entered.set()
            assert release.wait(5)
        return board

    monkeypatch.setattr(BoardStore, "_apply_locked", paused_apply)
    operations = [
        {"op_id": "batch-first", "kind": "item_add", "item": {"id": "first"}},
        {"op_id": "batch-second", "kind": "item_add", "item": {"id": "second"}},
    ]
    with ThreadPoolExecutor(max_workers=1) as clients:
        pending = clients.submit(first.apply_batch, board_id, EDITOR, operations)
        assert entered.wait(5)
        assert second.get_board(board_id)["revision"] == 0
        release.set()
        assert pending.result()["revision"] == 2


def test_workspace_auto_layout_and_populate_pipeline(tmp_path):
    from spec_workbench import cli, design, scaffold
    from spec_workbench.board_workspace import Workspace

    repo = tmp_path / "study-repo"
    repo.mkdir()
    tree = design.Tree(repo)
    tree.git("init", "-b", "main")
    tree.git("config", "user.email", "researcher@example.invalid")
    tree.git("config", "user.name", "Researcher")
    scaffold.init(tree, "owner", "backup")

    ws = Workspace(tmp_path / "ws.sqlite3", tree)
    study = ws.boards.create_board("Pipeline Study", "study")
    populated = ws.populate_pipeline(study["id"], EDITOR)
    refs = {item["ref"] for item in populated["items"]}
    assert "artifact:input" in refs
    assert "artifact:preprocessing" in refs
    assert "artifact:modeling" in refs
    assert len(populated["links"]) >= 2

    # Scramble coordinates and verify layout_board restores topological Y ordering
    for item in populated["items"]:
        ws.boards.apply(
            study["id"],
            EDITOR,
            {
                "op_id": f"scramble-{item['id']}",
                "kind": "item_edit",
                "item_id": item["id"],
                "patch": {"x": 5, "y": 5},
                "expected": {"x": item["versions"]["x"], "y": item["versions"]["y"]},
            },
        )
    tidied = cli.dispatch(
        cli.parser().parse_args(
            [
                "--root",
                str(tree.root),
                "--board-db",
                str(tmp_path / "ws.sqlite3"),
                "board",
                "layout",
                study["id"],
            ]
        )
    )
    by_ref = {item["ref"]: item for item in tidied["items"]}
    assert by_ref["artifact:input"]["y"] < by_ref["artifact:preprocessing"]["y"]
    assert by_ref["artifact:preprocessing"]["y"] < by_ref["artifact:modeling"]["y"]
