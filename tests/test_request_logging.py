"""Verify each HTTP request logs one safe summary line to stderr."""

import json
import re
import threading
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from spec_workbench import design, scaffold
from spec_workbench.server import make_server


@pytest.fixture
def logged_server(tmp_path):
    tree = design.Tree(tmp_path)
    tree.git("init", "-b", "main")
    tree.git("config", "user.email", "researcher@example.invalid")
    tree.git("config", "user.name", "Researcher")
    scaffold.init(tree, "owner", "backup")
    tree.git("add", "-A")
    tree.git("commit", "-m", "Baseline")
    base = design.Tree.open(tree.root, "HEAD")
    design.approve(tree, "v0.1.0", base.ref)
    with make_server(tree, 0, Path("web/dist")) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        origin = f"http://127.0.0.1:{server.server_port}"
        try:
            yield origin
        finally:
            server.shutdown()
            worker.join()


def test_request_logs_method_path_status_duration_without_query_token_or_body(
    logged_server, capsys
):
    origin = logged_server
    session = json.load(urlopen(origin + "/api/session"))
    capsys.readouterr()

    with urlopen(origin + "/api/status?from=v0.1.0&secret=query-token") as response:
        assert response.status == 200
    err = capsys.readouterr().err
    lines = err.strip().splitlines()
    assert len(lines) == 1
    assert re.fullmatch(r"GET /api/status 200 \d+\.\dms", lines[0])
    assert "query-token" not in err
    assert "from=" not in err

    headers = {
        "Origin": origin,
        "Content-Type": "application/json",
        "X-Workbench-Token": session["token"],
    }
    flowchart = "flowchart TD\n  input --> modeling\n"
    req = Request(
        origin + "/api/pipeline/export",
        data=design.json_bytes({"mermaid": flowchart, "expected": None}),
        headers=headers,
    )
    with urlopen(req) as response:
        assert response.status == 200
    err = capsys.readouterr().err
    lines = err.strip().splitlines()
    assert len(lines) == 1
    assert re.fullmatch(r"POST /api/pipeline/export 200 \d+\.\dms", lines[0])
    assert session["token"] not in err
    assert "flowchart" not in err

    conflict_req = Request(
        origin + "/api/pipeline/export",
        data=design.json_bytes({"mermaid": flowchart, "expected": None}),
        headers=headers,
    )
    with pytest.raises(HTTPError) as error:
        urlopen(conflict_req)
    assert error.value.code == 409
    err = capsys.readouterr().err
    lines = err.strip().splitlines()
    assert len(lines) == 1
    assert re.fullmatch(r"POST /api/pipeline/export 409 \d+\.\dms", lines[0])
    assert session["token"] not in err
