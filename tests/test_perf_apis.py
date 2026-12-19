import http.client
import json
import threading
from contextlib import contextmanager
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen

import pytest
import yaml

from spec_workbench import design, review, scaffold
from spec_workbench.board_workspace import Workspace, local_database
from spec_workbench.boards import BoardInvalid
from spec_workbench.server import make_server

ACTOR = {"id": "author", "role": "editor", "verified": False}


def _repo(path: Path) -> design.Tree:
    path.mkdir(parents=True, exist_ok=True)
    tree = design.Tree(path)
    tree.git("init", "-b", "main")
    tree.git("config", "user.email", "author@example.invalid")
    tree.git("config", "user.name", "Author")
    scaffold.init(tree, "owner", "backup")
    manifest = design.manifest(tree)
    manifest["processes"]["architecture"]["code"] = ["src/**"]
    tree.path(design.MANIFEST).write_text(yaml.safe_dump(manifest, sort_keys=False))
    (path / "src").mkdir()
    (path / "src" / "study.py").write_text("value = 1\n")
    design.atomic_write(
        tree.path(design.LOCK), design.json_bytes(design.snapshot(tree, strict=True))
    )
    tree.git("add", "-A")
    tree.git("commit", "-m", "Baseline")
    return tree


@contextmanager
def _serve(tree):
    server = make_server(tree, 0, Path("web/dist"))
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    origin = f"http://127.0.0.1:{server.server_port}"
    try:
        yield origin, server
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


def _get(origin: str, path: str):
    with urlopen(origin + path) as response:
        return response.status, response.headers, json.load(response)


def test_context_computes_each_changed_file_diff_once(tmp_path, monkeypatch):
    tree = _repo(tmp_path / "repo")
    base = design.Tree.open(tree.root, "HEAD")
    tree.path("docs/design/preprocessing.md").write_text(
        tree.read("docs/design/preprocessing.md").decode() + "\nextra\n"
    )
    tree.path("docs/design/modeling.md").write_text(
        tree.read("docs/design/modeling.md").decode() + "\nextra\n"
    )
    calls = []
    original = review.diff_result

    def spy(before, after, old, new):
        calls.append((old, new))
        return original(before, after, old, new)

    monkeypatch.setattr(review, "diff_result", spy)
    result = review.context(base, design.Tree(tree.root))
    assert len(calls) == len(result["diffs"])
    assert len(calls) == 2


def test_session_does_not_compute_impact_or_repro(tmp_path, monkeypatch):
    tree = _repo(tmp_path / "repo")

    def forbidden(*args, **kwargs):
        raise AssertionError("session must not compute repository impact")

    monkeypatch.setattr(design, "impact", forbidden)
    monkeypatch.setattr("spec_workbench.repro.status_map", forbidden)
    with _serve(tree) as (origin, _server):
        status, _headers, body = _get(origin, "/api/session")
    assert status == 200
    assert body["workspace_id"]
    assert "artifact_status" not in body


def test_artifact_status_route_reports_current_working_tree(tmp_path):
    tree = _repo(tmp_path / "repo")
    (tree.root / "src" / "study.py").write_text("value = 2\n")
    with _serve(tree) as (origin, _server):
        status, _headers, body = _get(origin, "/api/artifact-status")
    assert status == 200
    assert body["artifact_status"]["architecture"]["affected"] is True


def test_history_returns_only_requested_artifact(tmp_path):
    tree = _repo(tmp_path / "repo")
    base = design.Tree.open(tree.root, "HEAD")
    tree.path("docs/design/preprocessing.md").write_text(
        tree.read("docs/design/preprocessing.md").decode() + "selected line\n"
    )
    tree.path("docs/design/modeling.md").write_text(
        tree.read("docs/design/modeling.md").decode() + "other line\n"
    )
    (tree.root / "src" / "study.py").write_text("value = 2\n")
    with _serve(tree) as (origin, _server):
        status, _headers, body = _get(origin, "/api/history?id=preprocessing&from=" + base.ref)
        with pytest.raises(HTTPError) as error:
            urlopen(origin + "/api/history?id=typo&from=" + base.ref)
    assert status == 200
    assert body["stats"] == {"added": 1, "removed": 0}
    assert "selected line" in body["diff"]
    assert "other line" not in body["diff"]
    assert "src/study.py" not in body["diff"]
    assert error.value.code == 400


def test_board_history_tail_is_bounded_and_reports_revision(tmp_path):
    workspace = Workspace(local_database(tmp_path / "repo"))
    board = workspace.boards.create_board("History")
    store = workspace.boards
    ops = [
        {
            "op_id": f"add-{index}",
            "kind": "item_add",
            "item": {"id": f"i-{index}", "kind": "card", "title": f"Item {index}"},
        }
        for index in range(6)
    ]
    store.apply_batch(board["id"], ACTOR, ops)
    tail = store.history(board["id"], since=0, tail=4)
    assert [row["revision"] for row in tail["changes"]] == [3, 4, 5, 6]
    assert tail["revision"] == 6
    assert tail["has_more"] is True
    latest = store.history(board["id"], since=6)
    assert latest["changes"] == []
    assert latest["has_more"] is False
    with pytest.raises(BoardInvalid):
        store.history(board["id"], since=0, tail=501)


def test_review_get_revalidates_with_strong_etag(tmp_path):
    tree = _repo(tmp_path / "repo")
    workspace = Workspace(local_database(tree.root), tree)
    board = workspace.boards.create_board("Review board")
    workspace.boards.apply(
        board["id"],
        ACTOR,
        {
            "op_id": "item-add",
            "kind": "item_add",
            "item": {"id": "note", "kind": "note", "title": "Note"},
        },
    )
    board_state = workspace.boards.get_board(board["id"])
    created = workspace.handle(
        "POST",
        f"/api/boards/{board['id']}/reviews",
        {},
        ACTOR,
        {
            "op_id": "review-create",
            "title": "Review",
            "objective": "Test validator",
            "owner": "decision-owner",
            "results": "Verify ETag",
            "review_kind": "design",
            "reviewers": ["reviewer"],
            "item_ids": ["note"],
            "expected_revision": board_state["revision"],
        },
    ).value
    with _serve(tree) as (origin, _server):
        parsed = origin.removeprefix("http://")
        host, port = parsed.split(":")
        connection = http.client.HTTPConnection(host, int(port))
        connection.request("GET", f"/api/reviews/{created['id']}")
        response = connection.getresponse()
        body = response.read()
        etag = response.getheader("ETag")
        assert response.status == 200 and body
        assert etag
        assert response.getheader("Cache-Control") == "private, no-cache"
        connection.request("GET", f"/api/reviews/{created['id']}", headers={"If-None-Match": etag})
        response = connection.getresponse()
        body = response.read()
        connection.close()
    assert response.status == 304
    assert body == b""
