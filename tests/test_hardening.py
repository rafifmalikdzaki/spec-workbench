import json
import threading
from pathlib import Path
from urllib.request import urlopen

import pytest
import yaml

from spec_workbench import cli, design, evidence, scaffold
from spec_workbench.board_workspace import Workspace, local_database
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


def test_long_base_operation_ids_are_unique_for_layout_and_population(tmp_path):
    tree = _repo(tmp_path / "repo")
    workspace = Workspace(local_database(tree.root), tree)
    board = workspace.boards.create_board("Batch ids")
    base_op = "x" * 80

    workspace.boards.apply_batch(
        board["id"],
        ACTOR,
        [
            {
                "op_id": "seed-a",
                "kind": "item_add",
                "item": {"id": "a", "kind": "card", "title": "A", "x": 9999, "y": 9999},
            },
            {
                "op_id": "seed-b",
                "kind": "item_add",
                "item": {"id": "b", "kind": "card", "title": "B", "x": 9990, "y": 9990},
            },
        ],
    )
    laid_out = workspace.layout_board(board["id"], ACTOR, {"op_id": base_op})
    assert laid_out["revision"] > 2

    empty = workspace.boards.create_board("Populated")
    populated = workspace.populate_pipeline(empty["id"], ACTOR, {"op_id": base_op})
    assert len(populated["items"]) == 7
    assert len(populated["links"]) == 6


def test_loaded_evidence_source_uses_public_url_allowlist():
    run = {
        "provider": "json",
        "id": "run",
        "classification": "synthetic",
        "fetched_at": evidence.now(),
        "source": "javascript:alert(1)",
        "status": "ok",
        "metrics": {"accuracy": 1.0},
        "parameters": {},
        "environment": {},
        "provenance": {},
    }
    raw = design.json_bytes({"schema": 1, "digest": design.digest(run), "run": run})
    loaded = design.evidence_snapshot(raw)
    assert loaded["source"] is None


def test_session_exposes_stable_distinct_workspace_ids(tmp_path):
    first = _repo(tmp_path / "first")
    second = _repo(tmp_path / "second")

    def session_id(tree):
        server = make_server(tree, 0, Path("web/dist"))
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            return json.load(urlopen(f"http://127.0.0.1:{server.server_port}/api/session"))[
                "workspace_id"
            ]
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=5)

    first_id = session_id(first)
    assert first_id
    assert first_id == session_id(first)
    assert first_id != session_id(second)


def test_diff_rejects_unknown_artifact_but_accepts_known_unchanged(tmp_path):
    tree = _repo(tmp_path / "repo")
    unchanged = cli.dispatch(
        cli.parser().parse_args(
            ["--root", str(tree.root), "diff", "--from", "HEAD", "--artifact", "input"]
        )
    )
    assert unchanged["diffs"] == {}
    with pytest.raises(design.DesignError, match="Unknown artifact"):
        cli.dispatch(
            cli.parser().parse_args(
                ["--root", str(tree.root), "diff", "--from", "HEAD", "--artifact", "typo"]
            )
        )
