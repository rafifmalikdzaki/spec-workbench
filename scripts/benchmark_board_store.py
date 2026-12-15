"""Benchmark the current JSON-snapshot board store at increasing board sizes."""

from __future__ import annotations

import argparse
import json
import statistics
import tempfile
import time
from pathlib import Path

from spec_workbench.board_workspace import Workspace
from spec_workbench.boards import BoardStore

ACTOR = {"id": "benchmark", "role": "editor", "verified": False}


def item(index: int) -> dict:
    return {
        "id": f"item-{index}",
        "kind": "card",
        "title": f"Card {index}",
        "text": "Deterministic benchmark card",
        "x": (index % 10) * 280,
        "y": (index // 10) * 180,
        "width": 240,
        "height": 140,
    }


def measure(operation, repeats: int) -> list[float]:
    samples = []
    for _ in range(repeats):
        started = time.perf_counter_ns()
        operation()
        samples.append((time.perf_counter_ns() - started) / 1_000_000)
    return samples


def percentile(samples: list[float], fraction: float) -> float:
    ordered = sorted(samples)
    index = min(len(ordered) - 1, round((len(ordered) - 1) * fraction))
    return ordered[index]


def run_size(size: int, repeats: int, directory: Path) -> dict:
    database = directory / f"boards-{size}.sqlite3"
    store = BoardStore(database)
    overview_workspace = Workspace(database)
    board = store.create_board(f"Benchmark {size}")
    board_id = board["id"]
    store.apply_batch(
        board_id,
        ACTOR,
        [
            {"op_id": f"add-{index}", "kind": "item_add", "item": item(index)}
            for index in range(size)
        ],
    )
    loaded = store.get_board(board_id)
    item_id = loaded["items"][0]["id"]
    current = loaded["items"][0]

    def edit() -> None:
        nonlocal current
        next_x = current["x"] + 1
        result = store.apply(
            board_id,
            ACTOR,
            {
                "op_id": f"edit-{time.perf_counter_ns()}",
                "kind": "item_edit",
                "item_id": item_id,
                "patch": {"x": next_x},
                "expected": {"x": current["versions"]["x"]},
            },
        )
        current = next(item for item in result["items"] if item["id"] == item_id)

    reads = measure(lambda: store.get_board(board_id), repeats)
    edits = measure(edit, repeats)
    overviews = measure(overview_workspace.overview, repeats)
    return {
        "items": size,
        "json_bytes": len(json.dumps(loaded)),
        "read_ms": {
            "median": statistics.median(reads),
            "p95": percentile(reads, 0.95),
        },
        "edit_ms": {
            "median": statistics.median(edits),
            "p95": percentile(edits, 0.95),
        },
        "overview_ms": {
            "median": statistics.median(overviews),
            "p95": percentile(overviews, 0.95),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", nargs="+", type=int, default=[10, 100, 500])
    parser.add_argument("--repeats", type=int, default=20)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="spec-board-benchmark-") as folder:
        results = [run_size(size, args.repeats, Path(folder)) for size in args.sizes]
    print(json.dumps({"repeats": args.repeats, "results": results}, indent=2))


if __name__ == "__main__":
    main()
