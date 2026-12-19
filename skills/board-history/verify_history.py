"""Exhaustive bounded verification of BoardStore history and retry behavior."""

from __future__ import annotations

import itertools
import sys
import tempfile
from pathlib import Path

from spec_workbench.boards import BoardError, BoardStore

EDITOR = {"id": "verifier", "role": "editor", "verified": False}
COMMANDS = ("add", "edit", "comment", "rename")
MAX_LENGTH = 3


def build_operation(board, command, step):
    items = board["items"]
    current = next((item for item in items if item["id"] == "a"), items[0] if items else None)
    if command == "add":
        item_id = "a" if step % 2 == 0 else "b"
        return {
            "op_id": f"op-{step}-{command}",
            "kind": "item_add",
            "item": {"id": item_id, "kind": "card", "title": f"Item {item_id}"},
        }
    if command == "edit":
        if current is None:
            return {
                "op_id": f"op-{step}-{command}",
                "kind": "item_edit",
                "item_id": "a",
                "patch": {"x": 1},
                "expected": {"x": 0},
            }
        return {
            "op_id": f"op-{step}-{command}",
            "kind": "item_edit",
            "item_id": current["id"],
            "patch": {"x": current["x"] + 1},
            "expected": {"x": current["versions"]["x"]},
        }
    if command == "comment":
        return {
            "op_id": f"op-{step}-{command}",
            "kind": "thread_add",
            "thread_id": f"thread-{step}",
            "item_id": current["id"] if current else "a",
            "body": f"Comment {step}",
        }
    return {
        "op_id": f"op-{step}-{command}",
        "kind": "board_rename",
        "title": f"Board {step}",
        "expected_revision": board["revision"],
    }


def check(label, actual, expected, context):
    if actual != expected:
        raise AssertionError(
            f"{label} failed for {context}: actual={actual!r} expected={expected!r}"
        )


def probe(store, board_id, accepted, context):
    revision = store.get_board(board_id)["revision"]
    check("P0 revision matches accepted operations", revision, len(accepted), context)
    full = store.history(board_id, 0)
    check(
        "P1 full revision sequence",
        [row["revision"] for row in full["changes"]],
        list(range(1, revision + 1)),
        context,
    )
    check(
        "P1 full receipt order",
        [row["op_id"] for row in full["changes"]],
        [receipt for _, receipt in accepted],
        context,
    )
    check("P1 full has_more", full["has_more"], False, context)
    check("P2 revision", full["revision"], revision, context)
    for since in range(revision + 1):
        page = store.history(board_id, since)
        check(
            f"P1 since={since} revisions",
            [row["revision"] for row in page["changes"]],
            list(range(since + 1, revision + 1)),
            context,
        )
        check(f"P1 since={since} has_more", page["has_more"], False, context)
        retry = store.history(board_id, since)
        check(f"P4 repeat since={since}", retry, page, context)
    for tail in (1, 2, 3, 5, 160):
        page = store.history(board_id, 0, tail=tail)
        expected = accepted[-tail:]
        check(
            f"P2 tail={tail} revisions",
            [(row["revision"], row["op_id"]) for row in page["changes"]],
            expected,
            context,
        )
        check(f"P2 tail={tail} revision", page["revision"], revision, context)
        check(
            f"P2 tail={tail} has_more",
            page["has_more"],
            len(accepted) > len(page["changes"]),
            context,
        )


def verify_sequence(sequence):
    context = f"sequence={sequence!r}"
    with tempfile.TemporaryDirectory(prefix="board-history-verify-") as folder:
        store = BoardStore(Path(folder) / "boards.sqlite3")
        board_id = store.create_board("Verification board")["id"]
        accepted = []
        probe(store, board_id, accepted, context)
        for step, command in enumerate(sequence):
            board = store.get_board(board_id)
            before = board["revision"]
            operation = build_operation(board, command, step)
            try:
                result = store.apply(board_id, EDITOR, operation)
                if result["revision"] == before + 1:
                    accepted.append((result["revision"], operation["op_id"]))
                    replay = store.apply(board_id, EDITOR, operation)
                    check(
                        "P3 accepted receipt replay revision",
                        replay["revision"],
                        result["revision"],
                        context + f" step={step}",
                    )
                    replay_history = store.history(board_id, 0)
                    check(
                        "P3 accepted receipt replay history",
                        len(replay_history["changes"]),
                        len(accepted),
                        context + f" step={step}",
                    )
                else:
                    check(
                        "P0 accepted operation advances revision",
                        result["revision"],
                        before,
                        context + f" step={step}",
                    )
            except BoardError:
                check(
                    "P3 rejected operation leaves revision",
                    store.get_board(board_id)["revision"],
                    before,
                    context + f" step={step}",
                )
            probe(store, board_id, accepted, context + f" step={step}")


def main():
    checked = 0
    try:
        for length in range(MAX_LENGTH + 1):
            for sequence in itertools.product(COMMANDS, repeat=length):
                verify_sequence(sequence)
                checked += 1
    except AssertionError as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1
    print(
        f"PASS: {checked} command sequences, length <= {MAX_LENGTH}, "
        f"{len(COMMANDS)} operations; contiguous since pages, bounded tails, "
        "receipt replay, and rejected-write rollback hold."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
