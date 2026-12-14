import json
import os
import threading
from contextlib import contextmanager
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from spec_workbench import design, scaffold
from spec_workbench.board_auth import SharedAccess
from spec_workbench.board_workspace import Workspace
from spec_workbench.cli import dispatch, parser
from spec_workbench.server import make_server


def invoke(root, *args):
    return dispatch(parser().parse_args(["--root", str(root), *args]))


def brief(revision, item="note-a", owner="team-editor", reviewer="team-reviewer"):
    return {
        "title": "Hold out complete groups",
        "objective": "Explain the independence assumption",
        "owner": owner,
        "results": "Verify that no group appears in both partitions",
        "review_kind": "design",
        "reviewers": [reviewer],
        "item_ids": [item],
        "expected_revision": revision,
    }


def test_local_actor_falls_back_to_numeric_uid_without_passwd_entry(monkeypatch):
    import getpass

    from spec_workbench.board_auth import local_actor

    monkeypatch.delenv("SPEC_BOARD_ACTOR", raising=False)
    monkeypatch.setattr(getpass, "getuser", lambda: (_ for _ in ()).throw(KeyError("uid")))
    actor = local_actor()
    assert actor["id"] == str(os.getuid())
    assert actor["role"] == "admin"
    monkeypatch.setenv("SPEC_BOARD_ACTOR", "named")
    assert local_actor()["id"] == "named"
    assert local_actor("explicit")["id"] == "explicit"


def test_cli_local_board_requires_no_git_repository(tmp_path):
    assert invoke(tmp_path, "board", "list")["boards"][0]["kind"] == "master"
    board = invoke(tmp_path, "board", "new", "Grouped study")
    board_id = board["id"]
    card = [
        "board",
        "add",
        board_id,
        "Split by group",
        "--item-id",
        "note-a",
        "--op-id",
        "create-note",
    ]
    saved = invoke(tmp_path, *card)
    assert invoke(tmp_path, *card) == saved
    assert [item["title"] for item in saved["items"]] == ["Split by group"]
    invoke(tmp_path, "board", "comment", board_id, "note-a", "Private discussion")
    context = invoke(tmp_path, "board", "context", board_id, "--item", "note-a")
    assert "Private discussion" not in json.dumps(context)
    review_file = tmp_path / "review.json"
    review_file.write_bytes(design.json_bytes(brief(context["revision"])))
    pinned = invoke(
        tmp_path, "--identity", "team-editor", "review", "open", board_id, str(review_file)
    )
    assert len(pinned["snapshot"]["checklist"]) == 4
    exported = invoke(tmp_path, "review", "export", pinned["id"], "--format", "markdown")
    assert pinned["digest"] in exported
    assert "Private discussion" not in exported
    assert not pinned["snapshot"]["author"]["verified"]


def test_reference_source_is_pinned_in_the_review(tmp_path):
    tree = design.Tree(tmp_path)
    tree.git("init", "-b", "main")
    scaffold.init(tree, "owner", "backup")
    board = invoke(tmp_path, "board", "new", "Grouped study")
    card = invoke(
        tmp_path,
        "board",
        "add",
        board["id"],
        "Input assumptions",
        "--item-id",
        "note-a",
        "--ref",
        "artifact:input",
    )
    workspace = Workspace(tmp_path / ".spec-workbench" / "boards.sqlite3", tree)
    actor = {"id": "team-editor", "role": "editor", "verified": False}
    review = workspace.handle(
        "POST",
        f"/api/boards/{board['id']}/reviews",
        {},
        actor,
        brief(card["revision"]),
    ).value
    artifact = tmp_path / "docs/design/input.md"
    source = artifact.read_text()
    artifact.write_text(source + "\nNew assumption.\n")
    retrieved = workspace.reviews.get_review(review["id"])
    assert retrieved["digest"] == review["digest"]
    assert retrieved["snapshot"]["board"]["references"]["artifact:input"]["source"] == source


@contextmanager
def background(server):
    with server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            worker.join()


def test_hosted_members_use_server_auth_and_share_atomic_changes(tmp_path):
    access = SharedAccess(
        "https://board.example",
        {"team-editor": "editor", "team-reviewer": "member", "admin": "admin"},
        "dummy-test-key-1234567890-1234567890",
    )
    server = make_server(
        None, 0, tmp_path, root=tmp_path, database=tmp_path / "shared.sqlite3", access=access
    )
    with background(server) as origin:

        def request(path, *, actor="team-editor", token=None, payload=None, authed=True):
            headers = {"Host": access.host, "X-Workbench-User": actor}
            if authed:
                headers["X-Workbench-Proxy-Key"] = access.proxy_key
            if payload is not None:
                headers.update(
                    {
                        "Origin": access.origin,
                        "X-Workbench-Token": token,
                        "Content-Type": "application/json",
                    }
                )
            req = Request(
                origin + path,
                headers=headers,
                data=design.json_bytes(payload) if payload is not None else None,
            )
            with urlopen(req, timeout=4) as result:
                return json.load(result)

        with pytest.raises(HTTPError) as exc:
            request("/api/session", authed=False)
        assert exc.value.code == 403
        team_editor = request("/api/session")
        team_reviewer = request("/api/session", actor="team-reviewer")
        assert team_editor["manifest"] is None
        assert team_reviewer["actor"] == {"id": "team-reviewer", "role": "member", "verified": True}
        with pytest.raises(HTTPError) as exc:
            request(
                "/api/boards",
                actor="team-reviewer",
                token=team_editor["token"],
                payload={"title": "Cross-actor request"},
            )
        assert exc.value.code == 403
        board = request("/api/boards", token=team_editor["token"], payload={"title": "Study"})
        path = f"/api/boards/{board['id']}"
        board = request(
            path + "/ops",
            token=team_editor["token"],
            payload={
                "kind": "item_add",
                "op_id": "editor-add",
                "item": {"id": "note-a", "kind": "note", "title": "Check the split"},
            },
        )
        updated = request(
            path + "/ops",
            actor="team-reviewer",
            token=team_reviewer["token"],
            payload={
                "kind": "thread_add",
                "op_id": "reviewer-comment",
                "item_id": "note-a",
                "thread_id": "thread-a",
                "body": "Why groups?",
            },
        )
        assert updated["threads"][0]["comments"][0]["actor"]["id"] == "team-reviewer"
        changes = request(path + f"/changes?since={board['revision']}")["changes"]
        assert [change["op_id"] for change in changes] == ["reviewer-comment"]
        with pytest.raises(HTTPError) as exc:
            request(
                path + "/reviews",
                token=team_editor["token"],
                payload=brief(updated["revision"], reviewer="not-a-member"),
            )
        assert exc.value.code == 400
        pinned = request(
            path + "/reviews", token=team_editor["token"], payload=brief(updated["revision"])
        )
        assert (
            request(f"/api/reviews/{pinned['id']}", actor="team-reviewer")["digest"]
            == pinned["digest"]
        )
    assert not (tmp_path / ".spec-workbench").exists()


def test_unavailable_artifact_in_plain_git_repo_can_be_reviewed(tmp_path):
    tree = design.Tree(tmp_path)
    tree.git("init", "-b", "main")
    board = invoke(tmp_path, "board", "new", "Imported study")
    revision = invoke(
        tmp_path,
        "board",
        "add",
        board["id"],
        "Imported input",
        "--item-id",
        "note-a",
        "--ref",
        "artifact:input",
    )["revision"]
    context = invoke(tmp_path, "board", "context", board["id"], "--item", "note-a")
    assert context["references"] == {"artifact:input": {"available": False}}
    file = tmp_path / "proposal.json"
    file.write_bytes(design.json_bytes(brief(revision)))
    review = invoke(tmp_path, "--identity", "team-editor", "review", "open", board["id"], str(file))
    assert review["snapshot"]["board"]["references"] == context["references"]


def test_workspace_modes_keep_hosted_and_self_attested_writes_separate(tmp_path):
    database = tmp_path / "shared.sqlite3"
    Workspace(database, public_origin="https://board.example")
    with pytest.raises(ValueError, match="belongs to a shared workspace"):
        invoke(tmp_path, "--board-db", str(database), "board", "list")


def test_cli_rejects_null_payload_instead_of_listing_reviews(tmp_path):
    board = invoke(tmp_path, "board", "new", "Study")
    file = tmp_path / "null.json"
    file.write_text("null")
    with pytest.raises(ValueError, match="Expected a JSON object"):
        invoke(tmp_path, "review", "open", board["id"], str(file))


def test_serve_rejects_unauthenticated_non_loopback_bind(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from spec_workbench import board_cli, server

    called = []
    monkeypatch.setattr(server, "serve", lambda *args, **kwargs: called.append((args, kwargs)))
    args = SimpleNamespace(
        root=tmp_path,
        port=8790,
        database=None,
        access=None,
        identity=None,
        bind="0.0.0.0",
        shared_members=None,
        origin=None,
        board_db=None,
        allow_unauth_bind=False,
    )

    with pytest.raises(ValueError, match="Non-loopback"):
        board_cli.serve(args)
    assert called == []


def test_serve_allows_explicit_unauthenticated_non_loopback_bind(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from spec_workbench import board_cli, server

    called = []
    monkeypatch.setattr(server, "serve", lambda *args, **kwargs: called.append((args, kwargs)))
    args = SimpleNamespace(
        root=tmp_path,
        port=8790,
        database=None,
        access=None,
        identity=None,
        bind="0.0.0.0",
        shared_members=None,
        origin=None,
        board_db=None,
        allow_unauth_bind=True,
    )

    board_cli.serve(args)
    assert len(called) == 1
    assert called[0][1]["bind"] == "0.0.0.0"


def test_cli_uses_same_operations_over_local_http(tmp_path):
    server = make_server(None, 0, tmp_path, root=tmp_path, identity="browser-actor")
    with background(server) as origin:
        board = invoke(tmp_path, "--server", origin, "board", "new", "Browser board")
        saved = invoke(tmp_path, "--server", origin, "board", "add", board["id"], "Shared card")
        assert saved["items"][0]["title"] == "Shared card"
        assert invoke(tmp_path, "board", "show", board["id"]) == saved
        history = invoke(tmp_path, "board", "history", board["id"])
        assert history["changes"][0]["actor"]["id"] == "browser-actor"
