"""Verify missing required query and body parameters answer 400 with field names."""

import json
import threading
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from spec_workbench import design, scaffold
from spec_workbench.server import make_server


@pytest.fixture
def server_client(tmp_path):
    tree = design.Tree(tmp_path)
    tree.git("init", "-b", "main")
    tree.git("config", "user.email", "researcher@example.invalid")
    tree.git("config", "user.name", "Researcher")
    scaffold.init(tree, "owner", "backup")
    tree.git("add", "-A")
    tree.git("commit", "-m", "Baseline")
    with make_server(tree, 0, Path("web/dist")) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        origin = f"http://127.0.0.1:{server.server_port}"
        session = json.load(urlopen(origin + "/api/session"))
        headers = {
            "Origin": origin,
            "Content-Type": "application/json",
            "X-Workbench-Token": session["token"],
        }

        def request(path, payload=None):
            req = Request(
                origin + path,
                data=design.json_bytes(payload) if payload is not None else None,
                headers=headers if payload is not None else {},
            )
            with pytest.raises(HTTPError) as error:
                urlopen(req)
            return error.value.code, json.load(error.value)

        try:
            yield request
        finally:
            server.shutdown()
            worker.join()


@pytest.mark.parametrize(
    ("path", "field"),
    [
        ("/api/source", "id"),
        ("/api/status", "from"),
        ("/api/context", "from"),
        ("/api/blame", "id"),
    ],
)
def test_missing_required_query_field_returns_400(server_client, path, field):
    code, body = server_client(path)
    assert code == 400
    assert "query" in body["error"]
    assert field in body["error"]


@pytest.mark.parametrize(
    ("path", "payload", "missing"),
    [
        ("/api/pipeline/export", {}, "mermaid"),
        ("/api/source", {"expected": "abc", "source": "text"}, "id"),
        ("/api/source", {"id": "input", "source": "text"}, "expected"),
        ("/api/source", {"id": "input", "expected": "abc"}, "source"),
        ("/api/proposal/apply", {"proposal": "0" * 64, "index": 0}, "from"),
        ("/api/proposal/apply", {"from": "HEAD", "index": 0}, "proposal"),
        ("/api/proposal/apply", {"from": "HEAD", "proposal": "0" * 64}, "index"),
        ("/api/checkpoint", {"commit": "abc"}, "version"),
        ("/api/checkpoint", {"version": "v0.1.0"}, "commit"),
        ("/api/disposition", {"expected": "abc", "process": "input", "reason": "ok"}, "from"),
        ("/api/disposition", {"from": "HEAD", "process": "input", "reason": "ok"}, "expected"),
        ("/api/disposition", {"from": "HEAD", "expected": "abc", "reason": "ok"}, "process"),
        ("/api/disposition", {"from": "HEAD", "expected": "abc", "process": "input"}, "reason"),
    ],
)
def test_missing_required_body_field_returns_400(server_client, path, payload, missing):
    code, body = server_client(path, payload)
    assert code == 400
    assert "body" in body["error"]
    assert missing in body["error"]


def test_non_object_json_body_returns_400(server_client):
    code, body = server_client("/api/pipeline/export", [])
    assert code == 400
    assert "object" in body["error"]
