"""The pipeline export route: one fixed path, one atomic write, one hash check.

The browser draws the graph and sends the exact text, so these tests drive the
route the way the page does and read the bytes back off disk.
"""

import json
import threading
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
import yaml

from spec_workbench import design, scaffold
from spec_workbench.server import make_server

FLOWCHART = 'flowchart TD\n  input["Input"]\n  modeling["Modeling"]\n  modeling --> input\n'


def commit(tree, message):
    tree.git("add", "-A")
    tree.git("commit", "-m", message)
    return design.Tree.open(tree.root, "HEAD")


@pytest.fixture
def repository(tmp_path):
    tree = design.Tree(tmp_path)
    tree.git("init", "-b", "main")
    tree.git("config", "user.email", "researcher@example.invalid")
    tree.git("config", "user.name", "Researcher")
    scaffold.init(tree, "owner", "backup")
    config = design.manifest(tree)
    config["processes"]["modeling"]["depends_on"] = ["preprocessing"]
    tree.path(design.MANIFEST).write_text(yaml.safe_dump(config))
    return tree, commit(tree, "Research baseline")


@pytest.fixture
def client(repository):
    tree, base = repository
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

        def read(path):
            return json.load(urlopen(origin + path))

        def post(path, body, request_headers=None):
            request = Request(
                origin + path,
                data=design.json_bytes(body),
                headers=headers if request_headers is None else request_headers,
            )
            return json.load(urlopen(request))

        def status(path, body, request_headers=None):
            with pytest.raises(HTTPError) as error:
                post(path, body, request_headers)
            return error.value.code, json.load(error.value)

        try:
            yield tree, base, read, post, status
        finally:
            server.shutdown()
            worker.join()


def test_export_writes_the_file_when_absent(client):
    tree, _base, read, post, _status = client
    export = tree.root / design.PIPELINE
    assert not export.exists()
    # Nothing registered, nothing written yet: the page reads null and sends it.
    assert read("/api/pipeline/export") == {"hash": None}
    reply = post("/api/pipeline/export", {"mermaid": FLOWCHART, "expected": None})
    assert reply == {"hash": design.sha(FLOWCHART.encode())}
    assert export.read_bytes() == FLOWCHART.encode()
    # The write is atomic: no temporary sibling survives beside the file.
    assert [path.name for path in export.parent.iterdir() if path.name.startswith(".tmp")] == []
    assert read("/api/pipeline/export") == {"hash": design.sha(FLOWCHART.encode())}


def test_export_refuses_a_stale_expected_hash_and_leaves_the_file_byte_identical(client):
    tree, _base, read, post, status = client
    export = tree.root / design.PIPELINE
    first = post("/api/pipeline/export", {"mermaid": FLOWCHART, "expected": None})
    before = export.read_bytes()
    assert design.sha(before) == first["hash"]
    # A second page that still holds the old hash (or null) is refused.
    for stale in (None, "0" * 64):
        code, body = status(
            "/api/pipeline/export", {"mermaid": FLOWCHART + "%\n", "expected": stale}
        )
        assert code == 409
        assert body["current"] == first["hash"]
        assert export.read_bytes() == before
    # Nothing existed when read, but something exists now: also a conflict.
    export.unlink()
    post("/api/pipeline/export", {"mermaid": FLOWCHART, "expected": None})
    code, body = status("/api/pipeline/export", {"mermaid": FLOWCHART, "expected": None})
    assert code == 409
    assert body["current"] == design.sha(FLOWCHART.encode())
    # The hash the page read is the one that lands.
    updated = FLOWCHART + '  analysis["Analysis"]\n'
    reply = post("/api/pipeline/export", {"mermaid": updated, "expected": body["current"]})
    assert reply["hash"] == design.sha(updated.encode())
    assert read("/api/pipeline/export") == {"hash": reply["hash"]}
    assert export.read_text() == updated


def test_export_needs_the_session_token_and_a_flowchart(client):
    tree, _base, _read, post, status = client
    export = tree.root / design.PIPELINE
    code, _body = status("/api/pipeline/export", {"mermaid": FLOWCHART, "expected": None}, {})
    assert code == 403
    assert not export.exists()
    code, _body = status(
        "/api/pipeline/export", {"mermaid": "graph TD\n  a --> b\n", "expected": None}
    )
    assert code == 400
    assert not export.exists()
    assert post("/api/pipeline/export", {"mermaid": FLOWCHART, "expected": None})["hash"]
    assert export.read_text() == FLOWCHART
