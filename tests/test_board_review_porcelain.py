"""Tests for ergonomic board/review CLI verbs and remote board push/pull."""

import threading
from contextlib import contextmanager

import pytest

from spec_workbench.board_reviews import ReviewConflict, ReviewForbidden
from spec_workbench.board_workspace import WorkspaceError
from spec_workbench.cli import dispatch, parser
from spec_workbench.server import make_server


def _run(root, *args):
    return dispatch(parser().parse_args(["--root", str(root), *args]))


@contextmanager
def _local_server(root, database):
    server = make_server(None, 0, root, root=root, database=database, identity="remote-admin")
    with server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            worker.join()


def test_board_porcelain_lifecycle_without_json_files(tmp_path):
    board = _run(tmp_path, "board", "new", "Study board")
    board_id = board["id"]

    _run(
        tmp_path,
        "board",
        "add",
        board_id,
        "Input cohort",
        "--kind",
        "card",
        "--item-id",
        "cohort",
    )
    _run(
        tmp_path,
        "board",
        "add",
        board_id,
        "Preprocessing",
        "--kind",
        "card",
        "--item-id",
        "prep",
    )

    edited = _run(
        tmp_path,
        "board",
        "edit",
        board_id,
        "cohort",
        "--title",
        "Grouped cohort",
        "--text",
        "Hold out whole groups.",
        "--x",
        "120",
    )
    cohort = next(item for item in edited["items"] if item["id"] == "cohort")
    assert cohort["title"] == "Grouped cohort"
    assert cohort["text"] == "Hold out whole groups."
    assert cohort["x"] == 120.0

    linked = _run(
        tmp_path,
        "board",
        "connect",
        board_id,
        "prep",
        "cohort",
        "--label",
        "depends",
        "--link-id",
        "edge-1",
    )
    assert [link["id"] for link in linked["links"]] == ["edge-1"]

    commented = _run(
        tmp_path,
        "board",
        "comment",
        board_id,
        "cohort",
        "Why hold out?",
        "--op-id",
        "th-1",
    )
    assert len(commented["threads"]) == 1
    replied = _run(tmp_path, "board", "reply", board_id, "th-1", "Avoid leakage.")
    assert len(replied["threads"][0]["comments"]) == 2
    resolved = _run(tmp_path, "board", "resolve", board_id, "th-1")
    assert resolved["threads"][0]["resolved"] is True
    reopened = _run(tmp_path, "board", "resolve", board_id, "th-1", "--reopen")
    assert reopened["threads"][0]["resolved"] is False

    renamed = _run(tmp_path, "board", "rename", board_id, "Grouped study board")
    assert renamed["title"] == "Grouped study board"

    disconnected = _run(tmp_path, "board", "disconnect", board_id, "edge-1")
    assert disconnected["links"] == []

    removed = _run(tmp_path, "board", "rm", board_id, "prep")
    assert [item["id"] for item in removed["items"]] == ["cohort"]


def test_review_porcelain_lifecycle_without_json_files(tmp_path):
    board = _run(tmp_path, "--identity", "author", "board", "new", "Study review")
    board_id = board["id"]
    _run(
        tmp_path,
        "--identity",
        "author",
        "board",
        "add",
        board_id,
        "Group split",
        "--item-id",
        "split",
    )

    pinned = _run(
        tmp_path,
        "--identity",
        "author",
        "review",
        "open",
        board_id,
        "--title",
        "Verify group split",
        "--objective",
        "Keep subjects disjoint",
        "--owner",
        "owner",
        "--results",
        "Check group ID overlap",
        "--reviewer",
        "reviewer",
        "--item",
        "split",
        "--check",
        "Confirm no overlap",
    )
    review_id = pinned["id"]
    assert pinned["status"] == "open"
    assert len(pinned["snapshot"]["checklist"]) == 5

    _run(
        tmp_path,
        "--identity",
        "reviewer",
        "review",
        "block",
        review_id,
        "coherence",
        "Add subject ID check.",
        "--blocker-id",
        "blk-1",
    )
    with pytest.raises(ReviewForbidden):
        _run(
            tmp_path,
            "--identity",
            "reviewer",
            "review",
            "respond",
            review_id,
            "blk-1",
            "Cannot respond as reviewer",
        )
    _run(
        tmp_path,
        "--identity",
        "owner",
        "review",
        "respond",
        review_id,
        "blk-1",
        "Added assertion.",
    )
    _run(
        tmp_path,
        "--identity",
        "reviewer",
        "review",
        "resolve",
        review_id,
        "blk-1",
        "Verified assertion.",
    )

    for check in pinned["snapshot"]["checklist"]:
        _run(
            tmp_path,
            "--identity",
            "reviewer",
            "review",
            "judge",
            review_id,
            check["id"],
            "--pass",
        )

    commented = _run(
        tmp_path,
        "--identity",
        "peer",
        "review",
        "comment",
        review_id,
        "Looks solid.",
        "--item",
        "split",
    )
    assert len(commented["comments"]) == 1

    approved = _run(tmp_path, "--identity", "reviewer", "review", "approve", review_id)
    assert approved["status"] == "approved"
    md = _run(tmp_path, "review", "export", review_id, "--format", "markdown")
    assert "Verify group split" in md
    assert "Verified assertion." in md

    with pytest.raises(ReviewConflict):
        _run(
            tmp_path,
            "--identity",
            "reviewer",
            "review",
            "block",
            review_id,
            "coherence",
            "Too late",
        )


def test_board_push_and_pull_sync_with_remote_server(tmp_path):
    local_root = tmp_path / "local"
    local_root.mkdir()
    remote_root = tmp_path / "remote"
    remote_root.mkdir()

    with pytest.raises(WorkspaceError, match="Specify --server"):
        _run(local_root, "board", "push", "missing")

    board = _run(local_root, "board", "new", "Local study")
    _run(local_root, "board", "add", board["id"], "Draft card", "--item-id", "card-1")

    with _local_server(remote_root, remote_root / "remote.sqlite3") as url:
        pushed = _run(local_root, "--server", url, "board", "push", board["id"])
        assert pushed["action"] == "push"
        assert pushed["title"] == "Local study"

        remote_boards = _run(local_root, "--server", url, "board", "list")["boards"]
        assert any(entry["id"] == pushed["target_id"] for entry in remote_boards)

        _run(
            local_root,
            "--server",
            url,
            "board",
            "add",
            pushed["target_id"],
            "Remote note",
            "--item-id",
            "card-2",
        )
        pulled = _run(local_root, "--server", url, "board", "pull", pushed["target_id"])
        assert pulled["action"] == "pull"
        pulled_board = _run(local_root, "board", "show", pulled["target_id"])
        assert [item["id"] for item in pulled_board["items"]] == ["card-1", "card-2"]
