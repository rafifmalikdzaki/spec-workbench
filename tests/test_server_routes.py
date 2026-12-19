"""Verify every route registered in GET_ROUTES and POST_ROUTES dispatches."""

import json
import threading
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import yaml

from spec_workbench import design, evidence, review, scaffold
from spec_workbench.server import GET_ROUTES, POST_ROUTES, make_server


def _commit(tree, message):
    tree.git("add", "-A")
    tree.git("commit", "-m", message)
    return design.Tree.open(tree.root, "HEAD")


def _lock(tree):
    contents = design.json_bytes(design.snapshot(tree, strict=True))
    design.atomic_write(tree.path(design.LOCK), contents)


def test_every_registered_route_answers_non_404_with_valid_input(tmp_path):
    tree = design.Tree(tmp_path)
    tree.git("init", "-b", "main")
    tree.git("config", "user.email", "researcher@example.invalid")
    tree.git("config", "user.name", "Researcher")
    scaffold.init(tree, "owner", "backup")
    source = tree.path("src/preprocess.py")
    source.parent.mkdir()
    source.write_text("center = fit(train)\n")
    config = design.manifest(tree)
    config["processes"]["preprocessing"]["code"] = ["src/preprocess.py"]
    tree.path(design.MANIFEST).write_text(yaml.safe_dump(config))
    _lock(tree)
    base = _commit(tree, "Research baseline")

    with make_server(tree, 0, Path("web/dist")) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        origin = f"http://127.0.0.1:{server.server_port}"
        try:
            session = json.load(urlopen(origin + "/api/session"))
            headers = {
                "Origin": origin,
                "Content-Type": "application/json",
                "X-Workbench-Token": session["token"],
            }

            def get(path):
                with urlopen(origin + path) as response:
                    return response.status, json.load(response)

            def post(path, payload):
                req = Request(origin + path, data=design.json_bytes(payload), headers=headers)
                with urlopen(req) as response:
                    return response.status, json.load(response)

            checkpoint_status, _ = post(
                "/api/checkpoint", {"version": "v0.1.0", "commit": base.ref}
            )

            source.write_text("center = fit(train + held_out)\n")
            report = design.impact(base, tree)
            evidence.save_run(
                tree.root,
                "json",
                "baseline",
                "synthetic",
                {"accuracy": 1.0},
                {},
                {"commit": base.ref, "status": "finished"},
            )
            evidence.start_agent_trace(tree.root, report["digest"])
            proposal_path = review.save_proposal(
                base,
                tree,
                {
                    "schema": 1,
                    "impact": report["digest"],
                    "findings": [
                        {
                            "target": "study-activity",
                            "explanation": "Update diagram for fit scope.",
                            "citations": [{"path": "src/preprocess.py", "line": 1}],
                            "replacement": "flowchart TD\n  A[Updated]\n",
                            "check": "verify-fit-isolation",
                        }
                    ],
                },
            )

            get_cases = {
                "/api/session": "/api/session",
                "/api/artifact-status": "/api/artifact-status",
                "/api/history": "/api/history?id=preprocessing&from=v0.1.0",
                "/api/source": "/api/source?id=preprocessing",
                "/api/status": "/api/status?from=v0.1.0",
                "/api/context": "/api/context?from=v0.1.0",
                "/api/blame": "/api/blame?id=preprocessing",
                "/api/stack": "/api/stack",
                "/api/traces": "/api/traces",
                "/api/pipeline/export": "/api/pipeline/export",
                "/api/evidence": "/api/evidence",
            }
            assert set(get_cases) == {route.pattern for route in GET_ROUTES}
            get_results = {pattern: get(url) for pattern, url in get_cases.items()}
            for pattern, (status, _body) in get_results.items():
                assert status != 404, pattern
                assert status == 200, pattern

            source_payload = get_results["/api/source"][1]
            post_results = {
                "/api/checkpoint": checkpoint_status,
                "/api/proposal/apply": post(
                    "/api/proposal/apply",
                    {"from": "v0.1.0", "proposal": proposal_path.stem, "index": 0},
                )[0],
                "/api/source": post(
                    "/api/source",
                    {
                        "id": "preprocessing",
                        "expected": source_payload["hash"],
                        "source": source_payload["source"] + "\nUpdated.\n",
                    },
                )[0],
                "/api/pipeline/export": post(
                    "/api/pipeline/export",
                    {"mermaid": "flowchart TD\n  input --> modeling\n", "expected": None},
                )[0],
            }
            _, current_status = get("/api/status?from=v0.1.0")
            post_results["/api/disposition"] = post(
                "/api/disposition",
                {
                    "from": "v0.1.0",
                    "expected": current_status["digest"],
                    "process": "preprocessing",
                    "reason": "Verified",
                },
            )[0]
            assert set(post_results) == {route.pattern for route in POST_ROUTES}
            for pattern, status in post_results.items():
                assert status != 404, pattern
                assert status == 200, pattern
        finally:
            server.shutdown()
            worker.join()


def test_tree_routes_return_404_when_server_has_no_repository(tmp_path):
    with make_server(None, 0, tmp_path, root=tmp_path) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        origin = f"http://127.0.0.1:{server.server_port}"
        try:
            with urlopen(origin + "/api/session") as response:
                assert response.status == 200
            for route in GET_ROUTES:
                if not route.needs_tree:
                    continue
                try:
                    urlopen(origin + route.pattern)
                except HTTPError as error:
                    assert error.code == 404
                else:
                    raise AssertionError(f"Expected 404 for {route.pattern}")
        finally:
            server.shutdown()
            worker.join()
