"""Benchmark real Workbench HTTP routes against a deterministic synthetic fixture."""

from __future__ import annotations

import argparse
import json
import statistics
import tempfile
import threading
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

import yaml

from spec_workbench import design, evidence, scaffold
from spec_workbench.board_workspace import Workspace, local_database
from spec_workbench.server import make_server

ACTOR = {"id": "author", "role": "editor", "verified": False}


def _commit(tree: design.Tree, message: str) -> design.Tree:
    tree.git("add", "-A")
    tree.git("commit", "-m", message)
    return design.Tree.open(tree.root, "HEAD")


def _lock(tree: design.Tree) -> None:
    design.atomic_write(
        tree.path(design.LOCK), design.json_bytes(design.snapshot(tree, strict=True))
    )


def build_fixture(
    root: Path,
    *,
    changed_files: int = 100,
    board_items: int = 500,
    board_edits: int = 1500,
    review_comments: int = 50,
    traces: int = 30,
) -> dict:
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    tree = design.Tree(root)
    tree.git("init", "-b", "main")
    tree.git("config", "user.email", "benchmark@example.invalid")
    tree.git("config", "user.name", "Benchmark")
    scaffold.init(tree, "benchmark-owner", "benchmark-backup")
    manifest = design.manifest(tree)
    manifest["processes"]["architecture"]["code"] = ["src/**"]
    manifest["processes"]["preprocessing"]["code"] = ["src/**"]
    tree.path(design.MANIFEST).write_text(yaml.safe_dump(manifest, sort_keys=False))
    source_dir = root / "src"
    source_dir.mkdir(exist_ok=True)
    for index in range(changed_files):
        (source_dir / f"change_{index:03}.py").write_text(f"value = {index}\n")
    _lock(tree)
    _commit(tree, "Benchmark baseline")
    for index in range(changed_files):
        (source_dir / f"change_{index:03}.py").write_text(f"value = {index + 1}\n")

    report = design.impact(tree, design.Tree(root))
    for _ in range(traces):
        evidence.start_agent_trace(root, report["digest"])

    workspace = Workspace(local_database(root))
    board = workspace.boards.create_board("Benchmark board")
    board_id = board["id"]
    add_ops = [
        {
            "op_id": f"add-{index:05}",
            "kind": "item_add",
            "item": {
                "id": f"item-{index:05}",
                "kind": "card",
                "title": f"Benchmark item {index}",
                "text": "Deterministic board content for endpoint measurement.",
                "x": (index % 25) * 280,
                "y": (index // 25) * 180,
                "width": 240,
                "height": 140,
            },
        }
        for index in range(board_items)
    ]
    workspace.boards.apply_batch(board_id, ACTOR, add_ops)
    current = workspace.boards.get_board(board_id)
    versions = {item["id"]: item["versions"]["x"] for item in current["items"]}
    edit_ops = []
    for index in range(board_edits):
        item_id = f"item-{index % board_items:05}"
        edit_ops.append(
            {
                "op_id": f"edit-{index:05}",
                "kind": "item_edit",
                "item_id": item_id,
                "patch": {"x": (index + 1) * 3},
                "expected": {"x": versions[item_id]},
            }
        )
        versions[item_id] = board_items + len(edit_ops)
    if edit_ops:
        workspace.boards.apply_batch(board_id, ACTOR, edit_ops)
    current = workspace.boards.get_board(board_id)
    review = workspace.handle(
        "POST",
        f"/api/boards/{board_id}/reviews",
        {},
        ACTOR,
        {
            "op_id": "benchmark-review",
            "title": "Benchmark review",
            "objective": "Measure review endpoints.",
            "owner": "decision-owner",
            "results": "Synthetic fixture check.",
            "review_kind": "design",
            "reviewers": ["reviewer"],
            "item_ids": [current["items"][0]["id"]],
            "checklist": ["Synthetic checklist item"],
            "expected_revision": current["revision"],
        },
    ).value
    for index in range(review_comments):
        workspace.reviews.apply(
            review["id"],
            ACTOR,
            {
                "op_id": f"comment-{index:04}",
                "kind": "comment",
                "body": "Synthetic review note " + str(index),
                "item_id": current["items"][0]["id"],
            },
        )
    endpoints = [
        "/api/session",
        "/api/status?from=HEAD",
        "/api/context?from=HEAD",
        "/api/boards",
        f"/api/boards/{board_id}",
        f"/api/boards/{board_id}/changes?since=0",
        f"/api/boards/{board_id}/changes?since=0&tail=160",
        f"/api/boards/{board_id}/reviews",
        "/api/artifact-status",
        f"/api/reviews/{review['id']}",
        "/api/traces",
        "/api/evidence",
    ]
    return {
        "root": root,
        "tree": design.Tree(root),
        "board_id": board_id,
        "review_id": review["id"],
        "endpoints": endpoints,
        "summary": {
            "changed_files": changed_files,
            "board_items": board_items,
            "board_changes": board_items + board_edits,
            "review_comments": review_comments,
            "traces": traces,
        },
    }


def probe_json(url: str, timeout: float = 120) -> dict:
    started = time.perf_counter_ns()
    status = 0
    body = b""
    error = None
    try:
        with urlopen(url, timeout=timeout) as response:
            status = response.status
            body = response.read()
    except HTTPError as caught:
        status = caught.code
        body = caught.read()
        error = f"HTTP {status}"
    except (URLError, OSError) as caught:
        error = f"{type(caught).__name__}: {caught}"
    elapsed_ms = (time.perf_counter_ns() - started) / 1_000_000
    if error is None:
        try:
            json.loads(body)
        except (UnicodeDecodeError, json.JSONDecodeError) as caught:
            error = f"Invalid JSON: {type(caught).__name__}"
    return {
        "elapsed_ms": elapsed_ms,
        "bytes": len(body),
        "status": status,
        "error": error,
    }


def _percentile(samples: list[float], fraction: float) -> float:
    ordered = sorted(samples)
    return ordered[min(len(ordered) - 1, round((len(ordered) - 1) * fraction))]


def measure(origin: str, endpoints: list[str], *, runs: int) -> dict:
    if type(runs) is not int or runs <= 0:
        raise ValueError("runs must be a positive integer")
    origin = origin.rstrip("/")
    samples = {path: [] for path in endpoints}
    errors = []
    for _ in range(runs):
        for path in endpoints:
            result = probe_json(origin + path)
            samples[path].append(result)
            if result["error"]:
                errors.append({"path": path, **result})
    summary = {}
    for path, rows in samples.items():
        times = [row["elapsed_ms"] for row in rows]
        sizes = [row["bytes"] for row in rows]
        summary[path] = {
            "median_ms": round(statistics.median(times), 3),
            "p95_ms": round(_percentile(times, 0.95), 3),
            "median_bytes": round(statistics.median(sizes)),
            "max_bytes": max(sizes),
            "responses": len(rows),
            "errors": sum(bool(row["error"]) for row in rows),
        }
    return {
        "schema": 1,
        "runs": runs,
        "errors": len(errors),
        "error_details": errors,
        "endpoints": summary,
    }


def run(*, runs: int, root: Path | None = None) -> dict:
    if root is None:
        with tempfile.TemporaryDirectory(prefix="spec-workbench-benchmark-") as folder:
            return run(runs=runs, root=Path(folder) / "repo")
    started = time.perf_counter_ns()
    fixture = build_fixture(root)
    build_ms = (time.perf_counter_ns() - started) / 1_000_000
    assets = Path.cwd() / "web" / "dist"
    server = make_server(fixture["tree"], 0, assets)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        origin = f"http://127.0.0.1:{server.server_port}"
        measured = measure(origin, fixture["endpoints"], runs=runs)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
    return {
        "schema": 1,
        "fixture": fixture["summary"],
        "fixture_build_ms": round(build_ms, 1),
        **measured,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--json", action="store_true", help="Print JSON.")
    args = parser.parse_args()
    result = run(runs=args.runs)
    text = json.dumps(result, indent=2, sort_keys=True)
    if args.output:
        args.output.write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
