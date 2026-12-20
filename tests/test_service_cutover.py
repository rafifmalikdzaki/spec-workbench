"""Workspace cutover between the legacy SQLite stores and the catalog store."""

import hashlib
from types import SimpleNamespace

import pytest

from spec_workbench.board_cli import BoardClient
from spec_workbench.board_reviews import ReviewStore
from spec_workbench.board_workspace import Workspace, store_directory_for
from spec_workbench.boards import BoardForbidden, BoardStore
from spec_workbench.migration import migrate
from spec_workbench.review_service import ReviewService
from spec_workbench.server import make_server
from spec_workbench.workspace_service import WorkspaceService

EDITOR = {"id": "editor-one", "role": "editor", "verified": True}
MEMBER = {"id": "member-one", "role": "member", "verified": True}
REVIEWER = {"id": "reviewer-one", "role": "member", "verified": True}
OWNER = "owner-one"


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def add_item(workspace, board_id, item_id, title, op_id, actor=EDITOR, **extra):
    item = {"id": item_id, "kind": "card", "title": title, **extra}
    return workspace.handle(
        "POST",
        f"/api/boards/{board_id}/ops",
        {},
        actor,
        {"op_id": op_id, "kind": "item_add", "item": item},
    ).value


def get_board(workspace, board_id):
    return workspace.handle("GET", f"/api/boards/{board_id}", {}, EDITOR).value


def overview(workspace):
    return workspace.handle("GET", "/api/boards", {}, EDITOR).value


def history(workspace, board_id, query=None):
    return workspace.handle("GET", f"/api/boards/{board_id}/changes", query or {}, EDITOR).value


def make_study(workspace):
    master = next(board for board in overview(workspace)["boards"] if board["kind"] == "master")
    study = workspace.handle("POST", "/api/boards", {}, EDITOR, {"title": "Cutover study"}).value
    board = add_item(workspace, study["id"], "note-a", "Method note", "add-note")
    board = add_item(
        workspace,
        study["id"],
        "linked",
        "Linked board",
        "add-linked",
        ref=f"board:{master['id']}",
    )
    return master, board


def pin_review(workspace, board):
    payload = {
        "title": "Verify the method",
        "objective": "Explain the independence assumption",
        "owner": OWNER,
        "results": "Check that no group appears on both sides of the split",
        "review_kind": "design",
        "reviewers": [REVIEWER["id"]],
        "item_ids": ["note-a"],
        "expected_revision": board["revision"],
    }
    return workspace.handle("POST", f"/api/boards/{board['id']}/reviews", {}, EDITOR, payload).value


def judge_review(workspace, review, op_id):
    check_id = review["snapshot"]["checklist"][0]["id"]
    return workspace.handle(
        "POST",
        f"/api/reviews/{review['id']}/ops",
        {},
        REVIEWER,
        {"op_id": op_id, "kind": "judge", "check_id": check_id, "passed": True},
    ).value


def migrated_store(tmp_path):
    database = tmp_path / "boards.sqlite3"
    legacy = Workspace(database)
    master, board = make_study(legacy)
    review = pin_review(legacy, board)
    captured = SimpleNamespace(
        database=database,
        master=master,
        board_id=board["id"],
        review=review,
        overview=overview(legacy),
        board_before=get_board(legacy, board["id"]),
        history_before=history(legacy, board["id"]),
        history_limit_before=history(legacy, board["id"], {"since": "0", "limit": "1"}),
        review_before=legacy.reviews.get_review(review["id"]),
    )
    report = migrate(database, store_directory_for(database), apply=True)
    assert report.verified and report.status == "applied"
    captured.hash_after_migration = file_hash(database)
    return captured


def test_legacy_workspace_without_store_uses_sqlite_stores(tmp_path):
    database = tmp_path / "boards.sqlite3"
    assert not (store_directory_for(database) / "catalog.sqlite3").exists()
    workspace = Workspace(database)
    assert workspace.store_mode == "legacy"
    assert workspace.store_directory == tmp_path / "store"
    assert isinstance(workspace.boards, BoardStore)
    assert isinstance(workspace.reviews, ReviewStore)

    master, board = make_study(workspace)
    for _ in range(2):
        assert [item["kind"] for item in overview(workspace)["boards"]].count("master") == 1

    with pytest.raises(BoardForbidden):
        add_item(workspace, board["id"], "member-note", "Nope", "member-add", actor=MEMBER)
    board = workspace.handle(
        "POST",
        f"/api/boards/{board['id']}/ops",
        {},
        MEMBER,
        {
            "op_id": "member-comment",
            "kind": "thread_add",
            "thread_id": "discussion",
            "item_id": "note-a",
            "body": "Why groups?",
        },
    ).value

    context = workspace.handle(
        "GET", f"/api/boards/{board['id']}/context", {"items": "linked"}, EDITOR
    ).value
    reference = context["references"][f"board:{master['id']}"]
    assert reference["available"] is True
    assert reference["title"] == "Masterboard"

    review = pin_review(workspace, board)
    judged = judge_review(workspace, review, "judge-legacy")
    assert judged["revision"] == review["revision"] + 1
    assert get_board(workspace, board["id"])["open_reviews"][0]["id"] == review["id"]
    summaries = workspace.handle("GET", f"/api/boards/{board['id']}/reviews", {}, EDITOR).value[
        "reviews"
    ]
    assert [summary["id"] for summary in summaries] == [review["id"]]

    total = history(workspace, board["id"])
    assert total["revision"] == board["revision"]
    assert [change["op_id"] for change in total["changes"]] == [
        "add-note",
        "add-linked",
        "member-comment",
    ]
    limited = history(workspace, board["id"], {"since": "0", "limit": "2"})
    assert [change["op_id"] for change in limited["changes"]] == ["add-note", "add-linked"]
    assert limited["has_more"] is True
    tailed = history(workspace, board["id"], {"since": "0", "tail": "1"})
    assert [change["op_id"] for change in tailed["changes"]] == ["member-comment"]
    assert tailed["has_more"] is True
    assert history(workspace, board["id"], {"since": str(board["revision"])})["changes"] == []

    exported = workspace.handle("GET", f"/api/boards/{board['id']}/export", {}, EDITOR).value
    imported = workspace.handle("POST", "/api/boards/import", {}, EDITOR, exported).value
    assert imported["id"] != board["id"]
    assert imported["kind"] == "study"
    assert imported["revision"] == 0
    assert [item["id"] for item in imported["items"]] == ["note-a", "linked"]

    markdown = workspace.handle(
        "GET", f"/api/reviews/{review['id']}/export", {"format": "markdown"}, EDITOR
    )
    assert markdown.mime == "text/markdown; charset=utf-8"
    assert review["digest"] in markdown.value
    exported_review = workspace.handle(
        "GET", f"/api/reviews/{review['id']}/export", {"format": "json"}, EDITOR
    ).value
    assert exported_review["id"] == review["id"]


def test_store_workspace_serves_migrated_data_without_touching_legacy_file(tmp_path):
    migrated = migrated_store(tmp_path)
    catalog = store_directory_for(migrated.database) / "catalog.sqlite3"
    assert catalog.is_file()

    workspace = Workspace(migrated.database)
    assert workspace.store_mode == "store"
    assert workspace.store_directory == store_directory_for(migrated.database)
    assert isinstance(workspace.boards, WorkspaceService)
    assert isinstance(workspace.reviews, ReviewService)

    assert overview(workspace) == migrated.overview
    assert get_board(workspace, migrated.board_id) == migrated.board_before
    assert history(workspace, migrated.board_id) == migrated.history_before
    assert (
        history(workspace, migrated.board_id, {"since": "0", "limit": "1"})
        == migrated.history_limit_before
    )
    assert workspace.reviews.get_review(migrated.review["id"]) == migrated.review_before

    exported = workspace.handle("GET", f"/api/boards/{migrated.board_id}/export", {}, EDITOR).value
    assert exported["schema"] == 1
    assert exported["board"] == {
        key: value for key, value in migrated.board_before.items() if key != "open_reviews"
    }
    assert not any(key.startswith("_") for key in exported["board"])

    with pytest.raises(BoardForbidden):
        add_item(workspace, migrated.board_id, "member-note", "Nope", "member-add", actor=MEMBER)
    board = add_item(workspace, migrated.board_id, "analysis", "Analysis", "add-analysis")
    assert board["revision"] == migrated.board_before["revision"] + 1
    since = str(migrated.board_before["revision"])
    later = history(workspace, migrated.board_id, {"since": since})["changes"]
    assert [change["op_id"] for change in later] == ["add-analysis"]

    judged_migrated = judge_review(workspace, migrated.review, "judge-migrated")
    assert judged_migrated["revision"] == migrated.review["revision"] + 1

    review = pin_review(workspace, get_board(workspace, migrated.board_id))
    assert review["id"] != migrated.review["id"]
    judge_review(workspace, review, "judge-store")
    markdown = workspace.handle(
        "GET", f"/api/reviews/{review['id']}/export", {"format": "markdown"}, EDITOR
    )
    assert review["digest"] in markdown.value

    context = workspace.handle(
        "GET",
        f"/api/boards/{migrated.board_id}/context",
        {"items": "linked"},
        EDITOR,
    ).value
    board_reference = context["references"][f"board:{migrated.master['id']}"]
    assert board_reference["available"] is True
    assert board_reference["title"] == "Masterboard"

    add_item(
        workspace,
        migrated.board_id,
        "pinned-review",
        "Pinned review",
        "add-pinned-review",
        ref=f"review:{review['id']}",
    )
    context = workspace.handle(
        "GET",
        f"/api/boards/{migrated.board_id}/context",
        {"items": "pinned-review"},
        EDITOR,
    ).value
    pinned = context["references"][f"review:{review['id']}"]
    assert pinned == {
        "available": True,
        "id": review["id"],
        "digest": review["digest"],
        "title": review["snapshot"]["title"],
        "status": review["status"],
    }

    add_item(
        workspace,
        migrated.board_id,
        "missing-review-ref",
        "Missing review",
        "add-missing-review-ref",
        ref="review:missing-review",
    )
    context = workspace.handle(
        "GET",
        f"/api/boards/{migrated.board_id}/context",
        {"items": "missing-review-ref"},
        EDITOR,
    ).value
    assert context["references"] == {"review:missing-review": {"available": False}}

    imported = workspace.handle("POST", "/api/boards/import", {}, EDITOR, exported).value
    assert imported["revision"] == 0
    assert imported["title"] == "Cutover study"

    laid_out = workspace.handle(
        "POST",
        f"/api/boards/{migrated.board_id}/layout",
        {},
        EDITOR,
        {"op_id": "layout-store"},
    ).value
    note = next(item for item in laid_out["items"] if item["id"] == "note-a")
    assert (note["x"], note["y"]) == (40, 60)
    assert {item["id"] for item in laid_out["open_reviews"]} == {
        migrated.review["id"],
        review["id"],
    }
    assert [item["kind"] for item in overview(workspace)["boards"]].count("master") == 1
    assert file_hash(migrated.database) == migrated.hash_after_migration


def test_shared_store_workspace_derives_mode_from_public_origin(tmp_path):
    migrated = migrated_store(tmp_path)
    workspace = Workspace(migrated.database, None, public_origin="https://board.example")
    assert workspace.store_mode == "store"
    assert workspace.tree is None

    study = workspace.handle("POST", "/api/boards", {}, EDITOR, {"title": "Shared study"}).value
    board = add_item(workspace, study["id"], "note-a", "Shared note", "shared-add")
    assert board["items"][0]["title"] == "Shared note"
    review = pin_review(workspace, board)
    assert review["snapshot"]["board"]["public_origin"] == "https://board.example"

    assert Workspace(migrated.database).store_mode == "store"
    assert file_hash(migrated.database) == migrated.hash_after_migration


def test_board_client_local_mode_uses_migrated_store(tmp_path):
    migrated = migrated_store(tmp_path)
    args = SimpleNamespace(
        root=tmp_path,
        server=None,
        identity=EDITOR["id"],
        board_db=migrated.database,
    )
    client = BoardClient(args, local_only=True)
    assert client.workspace.store_mode == "store"

    saved = client.request(
        f"/api/boards/{migrated.board_id}/ops",
        payload={
            "op_id": "client-add",
            "kind": "item_add",
            "item": {"id": "client-note", "kind": "note", "title": "Via client"},
        },
    )
    assert "client-note" in [item["id"] for item in saved["items"]]
    assert file_hash(migrated.database) == migrated.hash_after_migration


def test_store_workspace_populate_pipeline_and_layout(tmp_path):
    from spec_workbench import design, scaffold

    repo = tmp_path / "repo"
    repo.mkdir()
    tree = design.Tree(repo)
    tree.git("init", "-b", "main")
    tree.git("config", "user.email", "researcher@example.invalid")
    tree.git("config", "user.name", "Researcher")
    scaffold.init(tree, "owner", "backup")

    database = tmp_path / "ws.sqlite3"
    legacy = Workspace(database, tree)
    study = legacy.boards.create_board("Pipeline Study", "study")
    populated = legacy.populate_pipeline(study["id"], EDITOR)

    report = migrate(database, store_directory_for(database), apply=True)
    assert report.verified and report.status == "applied"
    hash_after_migration = file_hash(database)

    workspace = Workspace(database, tree)
    assert workspace.store_mode == "store"
    again = workspace.populate_pipeline(study["id"], EDITOR, {"op_id": "populate-again"})
    assert again["revision"] == populated["revision"]
    assert {item.get("ref") for item in again["items"]} == {
        item.get("ref") for item in populated["items"]
    }

    fresh = workspace.boards.create_board("Store pipeline", "study")
    populated_store = workspace.populate_pipeline(fresh["id"], EDITOR, {"op_id": "populate-store"})
    refs = {item.get("ref") for item in populated_store["items"]}
    assert {"artifact:input", "artifact:preprocessing", "artifact:modeling"} <= refs
    assert len(populated_store["links"]) >= 2

    for item in populated_store["items"]:
        workspace.boards.apply(
            fresh["id"],
            EDITOR,
            {
                "op_id": f"scramble-{item['id']}",
                "kind": "item_edit",
                "item_id": item["id"],
                "patch": {"x": 5, "y": 5},
                "expected": {"x": item["versions"]["x"], "y": item["versions"]["y"]},
            },
        )
    laid_out = workspace.layout_board(fresh["id"], EDITOR, {"op_id": "layout-store"})
    assert (40, 60) in {(item["x"], item["y"]) for item in laid_out["items"]}
    assert file_hash(database) == hash_after_migration


def test_make_server_in_store_mode_does_not_touch_legacy_file(tmp_path):
    migrated = migrated_store(tmp_path)
    server = make_server(
        None,
        0,
        tmp_path,
        root=tmp_path,
        database=migrated.database,
        identity=EDITOR["id"],
    )
    try:
        assert file_hash(migrated.database) == migrated.hash_after_migration
    finally:
        server.server_close()
