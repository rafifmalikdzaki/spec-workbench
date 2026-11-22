"""State-machine checks for collaborative boards and field-level CAS.

These tests guard the promises of src/spec_workbench/boards.py under
arbitrary operation orders and concurrent writers: no dangling links,
retired IDs never resurrected, threads kept anchored to tracked items,
field-level and board-level CAS, role guards, master singleton, and
idempotent operation receipts. The companion TLA+ model in
skills/verify-boards/model explores all 4-step sequential interleavings.
"""

import json
import random
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from uuid import uuid4

import pytest

from spec_workbench.boards import (
    BoardConflict,
    BoardError,
    BoardForbidden,
    BoardInvalid,
    BoardNotFound,
    BoardStore,
)

EDITOR = {"id": "lin", "role": "editor", "verified": True}
ADMIN = {"id": "ada", "role": "admin", "verified": True}
MEMBER_1 = {"id": "sam", "role": "member", "verified": True}
MEMBER_1_UNVERIFIED = {"id": "sam", "role": "member", "verified": False}
MEMBER_2 = {"id": "mo", "role": "member", "verified": True}
COMMENT_OPERATIONS = {"thread_add", "thread_reply", "thread_resolve"}
FIELDS = ("kind", "title", "text", "x", "y", "width", "height", "ref")


def act(store, board_id, actor, kind, op_id=None, **fields):
    operation = {"op_id": op_id or uuid4().hex, "kind": kind, **fields}
    return store.apply(board_id, actor, operation)


def _raw_db(store, board_id):
    with closing(sqlite3.connect(store.path)) as db:
        db.row_factory = sqlite3.Row
        boards = [json.loads(row["state"]) for row in db.execute("SELECT state FROM board_states")]
        row = db.execute("SELECT state FROM board_states WHERE id = ?", (board_id,)).fetchone()
        assert row is not None
        raw = json.loads(row["state"])
        changes = db.execute(
            "SELECT revision, operation_id, operation, actor, target "
            "FROM board_changes WHERE board_id = ? ORDER BY revision",
            (board_id,),
        ).fetchall()
    return raw, boards, changes


def assert_board_invariants(
    store,
    board_id,
    *,
    prev_retired_items=None,
    prev_retired_links=None,
    prev_field_versions=None,
):
    """Verify structural, CAS, retirement, role, and receipt invariants."""
    public = store.get_board(board_id)
    raw, all_boards, db_changes = _raw_db(store, board_id)
    changes = store.changes(board_id, 0)

    assert sum(1 for entry in all_boards if entry["kind"] == "master") <= 1
    assert public["revision"] >= 0
    assert len(changes) == len(db_changes) == public["revision"]
    assert [row["revision"] for row in changes] == list(range(1, public["revision"] + 1))
    assert len({row["op_id"] for row in changes}) == len(changes)

    item_ids = [item["id"] for item in raw["items"]]
    live_items = set(item_ids)
    assert len(live_items) == len(item_ids)
    retired_items = set(raw["_retired_items"])
    assert len(retired_items) == len(raw["_retired_items"])
    assert live_items.isdisjoint(retired_items)
    if prev_retired_items is not None:
        assert prev_retired_items <= retired_items

    link_ids = [link["id"] for link in raw["links"]]
    live_links = set(link_ids)
    assert len(live_links) == len(link_ids)
    retired_links = set(raw["_retired_links"])
    assert len(retired_links) == len(raw["_retired_links"])
    assert live_links.isdisjoint(retired_links)
    if prev_retired_links is not None:
        assert prev_retired_links <= retired_links

    for link in raw["links"]:
        assert link["from"] in live_items
        assert link["to"] in live_items

    thread_ids = [thread["id"] for thread in raw["threads"]]
    assert len(set(thread_ids)) == len(thread_ids)
    known_items = live_items | retired_items
    thread_authors = {}
    for thread in raw["threads"]:
        assert thread["item_id"] in known_items
        comments = thread["comments"]
        assert comments
        assert comments[0]["id"] == thread["id"]
        comment_ids = [comment["id"] for comment in comments]
        assert len(set(comment_ids)) == len(comment_ids)
        first = comments[0]["actor"]
        thread_authors[thread["id"]] = (first["id"], first["verified"])

    field_versions = {}
    for item in raw["items"]:
        versions = item["versions"]
        assert set(versions) == set(FIELDS)
        for field, version in versions.items():
            assert 0 <= version <= public["revision"]
            if prev_field_versions is not None and (item["id"], field) in prev_field_versions:
                assert version >= prev_field_versions[(item["id"], field)]
            field_versions[(item["id"], field)] = version

    for change in changes:
        actor = change["actor"]
        if actor["role"] == "member":
            assert change["kind"] in COMMENT_OPERATIONS
            if change["kind"] == "thread_resolve":
                assert (actor["id"], actor["verified"]) == thread_authors[change["target"]]

    return public, retired_items, retired_links, field_versions


def test_guard_matrix_over_board_operations(tmp_path):
    store = BoardStore(tmp_path / "boards.sqlite3")
    board_id = store.create_board("Master", "master")["id"]
    state = store.create_board("Study")["id"]
    board = store.get_board(state)
    assert board["id"] != board_id

    # Members cannot perform any non-comment mutation, and failures keep op_ids free.
    blocked_ops = (
        ("op-add", "item_add", {"item": {"id": "a", "title": "A"}}),
        (
            "op-edit",
            "item_edit",
            {"item_id": "a", "patch": {"title": "B"}, "expected": {"title": 1}},
        ),
        ("op-rm", "item_remove", {"item_id": "a", "expected_revision": 0}),
        ("op-la", "link_add", {"link": {"id": "l1", "from": "a", "to": "a"}}),
        ("op-lr", "link_remove", {"link_id": "l1"}),
        ("op-ren", "board_rename", {"title": "Hijacked", "expected_revision": 0}),
    )
    for op_id, kind, fields in blocked_ops:
        with pytest.raises(BoardForbidden):
            act(store, state, MEMBER_1, kind, op_id=op_id, **fields)

    # Reuse the first rejected op_id immediately to prove no receipt stayed behind.
    added = act(store, state, EDITOR, "item_add", op_id="op-add", item={"id": "a", "title": "A"})
    versions = added["items"][0]["versions"]
    _, r_items, r_links, f_vers = assert_board_invariants(store, state)

    # Disjoint field edits succeed without blocking each other; stale versions fail cleanly.
    after_title = act(
        store,
        state,
        EDITOR,
        "item_edit",
        item_id="a",
        patch={"title": "A2"},
        expected={"title": versions["title"]},
    )
    after_pos = act(
        store,
        state,
        ADMIN,
        "item_edit",
        item_id="a",
        patch={"x": 42},
        expected={"x": versions["x"]},
    )
    with pytest.raises(BoardConflict, match="another edit") as conflict:
        act(
            store,
            state,
            EDITOR,
            "item_edit",
            item_id="a",
            patch={"title": "Stale"},
            expected={"title": versions["title"]},
        )
    assert conflict.value.current == after_pos
    with pytest.raises(BoardInvalid, match="positive"):
        act(
            store,
            state,
            EDITOR,
            "item_edit",
            item_id="a",
            patch={"title": "Partial rollback", "width": 0},
            expected={"title": after_title["revision"], "width": versions["width"]},
        )

    # Board CAS guards board_rename and item_remove.
    with pytest.raises(BoardConflict, match="board changed"):
        act(store, state, EDITOR, "board_rename", title="Stale", expected_revision=0)
    renamed = act(
        store,
        state,
        EDITOR,
        "board_rename",
        title="Renamed Study",
        expected_revision=after_pos["revision"],
    )

    # Links require live endpoints, cascade on item_remove, and never resurrect.
    act(store, state, EDITOR, "item_add", item={"id": "b", "title": "B"})
    act(store, state, EDITOR, "link_add", link={"id": "l_out", "from": "a", "to": "b"})
    act(store, state, EDITOR, "link_add", link={"id": "l_in", "from": "b", "to": "a"})
    act(store, state, EDITOR, "link_add", link={"id": "l_self", "from": "a", "to": "a"})

    # Threads anchor to live items; resolve enforces _same_actor (id, verified) for members.
    act(store, state, MEMBER_1, "thread_add", thread_id="t1", item_id="a", body="Check A")
    with pytest.raises(BoardConflict, match="already been used"):
        act(store, state, MEMBER_2, "thread_reply", thread_id="t1", comment_id="t1", body="dup")
    with pytest.raises(BoardForbidden):
        act(store, state, MEMBER_2, "thread_resolve", thread_id="t1", resolved=True)
    with pytest.raises(BoardForbidden):
        act(store, state, MEMBER_1_UNVERIFIED, "thread_resolve", thread_id="t1", resolved=True)
    resolved = act(store, state, MEMBER_1, "thread_resolve", thread_id="t1", resolved=True)
    assert resolved["revision"] > renamed["revision"]

    with pytest.raises(BoardConflict, match="board changed"):
        act(store, state, EDITOR, "item_remove", item_id="a", expected_revision=0)
    removed = act(
        store, state, EDITOR, "item_remove", item_id="a", expected_revision=resolved["revision"]
    )
    assert removed["links"] == []
    assert [item["id"] for item in removed["items"]] == ["b"]
    assert removed["threads"][0]["item_id"] == "a"

    _, r_items, r_links, f_vers = assert_board_invariants(
        store,
        state,
        prev_retired_items=r_items,
        prev_retired_links=r_links,
        prev_field_versions=f_vers,
    )
    assert r_items == {"a"}
    assert r_links == {"l_out", "l_in", "l_self"}

    with pytest.raises(BoardConflict, match="already been used"):
        act(store, state, EDITOR, "item_add", item={"id": "a"})
    with pytest.raises(BoardConflict, match="already been used"):
        act(store, state, EDITOR, "link_add", link={"id": "l_out", "from": "b", "to": "b"})
    with pytest.raises(BoardNotFound):
        act(store, state, MEMBER_1, "thread_add", thread_id="t2", item_id="a", body="late")
    # Existing threads stay replyable and resolvable by editors even after item removal.
    act(store, state, MEMBER_2, "thread_reply", thread_id="t1", comment_id="c1", body="noted")
    act(store, state, EDITOR, "thread_resolve", thread_id="t1", resolved=False)
    _, r_items, r_links, f_vers = assert_board_invariants(
        store,
        state,
        prev_retired_items=r_items,
        prev_retired_links=r_links,
        prev_field_versions=f_vers,
    )

    # Importing a second master board demotes it to study, clears verified, and tracks missing.
    snapshot = {
        "id": board_id,
        "title": "Copied Master",
        "kind": "master",
        "items": [{"id": "kept"}],
        "links": [],
        "threads": [
            {
                "id": "t_imp",
                "item_id": "missing_orig",
                "resolved": False,
                "comments": [
                    {
                        "id": "t_imp",
                        "body": "orphan",
                        "actor": MEMBER_1,
                        "created_at": "2026-11-22T00:00:00+00:00",
                    }
                ],
            }
        ],
    }
    imported = store.import_board(snapshot)
    assert imported["kind"] == "study"
    assert imported["threads"][0]["comments"][0]["actor"]["verified"] is False
    with pytest.raises(BoardConflict, match="already been used"):
        act(store, imported["id"], EDITOR, "item_add", item={"id": "missing_orig"})
    with pytest.raises(BoardForbidden):
        act(store, imported["id"], MEMBER_1, "thread_resolve", thread_id="t_imp", resolved=True)
    assert_board_invariants(store, imported["id"])


def test_operation_receipts_replay_rejection_and_collision(tmp_path):
    store = BoardStore(tmp_path / "boards.sqlite3")
    board_id = store.create_board("Receipts")["id"]
    add_op = {"op_id": "op-1", "kind": "item_add", "item": {"id": "n1", "title": "Note"}}

    first = store.apply(board_id, EDITOR, add_op)
    assert first["revision"] == 1
    assert store.apply(board_id, EDITOR, add_op) == first

    # Replaying an already-accepted write op after demotion is still a safe no-op.
    demoted = {**EDITOR, "role": "member"}
    assert store.apply(board_id, demoted, add_op) == first

    # Removing the item later does not resurrect it when the original add receipt replays.
    removed = act(store, board_id, EDITOR, "item_remove", item_id="n1", expected_revision=1)
    assert removed["items"] == []
    replayed_after_delete = store.apply(board_id, EDITOR, add_op)
    assert replayed_after_delete == removed
    assert replayed_after_delete["revision"] == 2

    # Same op_id with altered payload, different actor id, or changed verified bit fails.
    with pytest.raises(BoardConflict, match="already in use"):
        store.apply(board_id, EDITOR, {**add_op, "item": {"id": "n2"}})
    with pytest.raises(BoardConflict, match="already in use"):
        store.apply(board_id, ADMIN, add_op)
    with pytest.raises(BoardConflict, match="already in use"):
        store.apply(board_id, {**EDITOR, "verified": False}, add_op)

    # Rejected operations leave no receipt behind, keeping the op_id available.
    with pytest.raises(BoardInvalid):
        act(store, board_id, EDITOR, "item_add", op_id="op-free", item={"id": "bad", "width": -1})
    created = act(store, board_id, EDITOR, "item_add", op_id="op-free", item={"id": "ok"})
    assert created["revision"] == 3
    assert_board_invariants(store, board_id)


def _random_operation(rng, state, items_pool, links_pool, threads_pool):
    kind = rng.choice(
        [
            "item_add",
            "item_edit",
            "item_remove",
            "link_add",
            "link_remove",
            "thread_add",
            "thread_reply",
            "thread_resolve",
            "board_rename",
        ]
    )
    live_items = state["items"]
    live_links = state["links"]
    live_threads = state["threads"]

    if kind == "item_add":
        item_id = rng.choice(items_pool)
        return kind, {"item": {"id": item_id, "title": rng.choice(["A", "B", "C"])}}
    if kind == "item_edit":
        target = rng.choice(live_items) if live_items and rng.random() < 0.85 else None
        item_id = target["id"] if target else rng.choice(items_pool)
        field = rng.choice(["title", "x"])
        value = rng.choice(["T1", "T2"]) if field == "title" else rng.choice([0, 10, 20])
        if target and rng.random() < 0.8:
            expected_ver = target["versions"][field]
        else:
            expected_ver = rng.randint(0, max(1, state["revision"]))
        return kind, {
            "item_id": item_id,
            "patch": {field: value},
            "expected": {field: expected_ver},
        }
    if kind == "item_remove":
        item_id = (
            rng.choice(live_items)["id"]
            if live_items and rng.random() < 0.8
            else rng.choice(items_pool)
        )
        expected_rev = state["revision"] if rng.random() < 0.8 else rng.randint(0, 5)
        return kind, {"item_id": item_id, "expected_revision": expected_rev}
    if kind == "link_add":
        src = (
            rng.choice(live_items)["id"]
            if live_items and rng.random() < 0.8
            else rng.choice(items_pool)
        )
        dst = (
            rng.choice(live_items)["id"]
            if live_items and rng.random() < 0.8
            else rng.choice(items_pool)
        )
        return kind, {"link": {"id": rng.choice(links_pool), "from": src, "to": dst}}
    if kind == "link_remove":
        link_id = (
            rng.choice(live_links)["id"]
            if live_links and rng.random() < 0.8
            else rng.choice(links_pool)
        )
        return kind, {"link_id": link_id}
    if kind == "thread_add":
        item_id = (
            rng.choice(live_items)["id"]
            if live_items and rng.random() < 0.85
            else rng.choice(items_pool)
        )
        return kind, {
            "thread_id": rng.choice(threads_pool),
            "item_id": item_id,
            "body": rng.choice(["Why?", "Source?"]),
        }
    if kind == "thread_reply":
        thread_id = (
            rng.choice(live_threads)["id"]
            if live_threads and rng.random() < 0.85
            else rng.choice(threads_pool)
        )
        return kind, {
            "thread_id": thread_id,
            "comment_id": rng.choice(["c1", "c2", "t1"]),
            "body": rng.choice(["ok", "fixed"]),
        }
    if kind == "thread_resolve":
        thread_id = (
            rng.choice(live_threads)["id"]
            if live_threads and rng.random() < 0.85
            else rng.choice(threads_pool)
        )
        return kind, {"thread_id": thread_id, "resolved": rng.choice([True, False])}
    expected_rev = state["revision"] if rng.random() < 0.8 else rng.randint(0, 5)
    return kind, {"title": rng.choice(["Alpha", "Beta"]), "expected_revision": expected_rev}


def test_generated_operation_sequences_preserve_invariants(tmp_path):
    """Replay 400 seeded operation sequences against a real BoardStore."""
    store = BoardStore(tmp_path / "boards.sqlite3")
    board_id = store.create_board("Fuzz Study")["id"]
    rng = random.Random(20261122)
    actors = [EDITOR, ADMIN, MEMBER_1, MEMBER_1_UNVERIFIED, MEMBER_2]
    items_pool = ["i1", "i2", "i3"]
    links_pool = ["l1", "l2"]
    threads_pool = ["t1", "t2"]
    op_pool = [f"o{index}" for index in range(24)]
    seen: dict[str, tuple[str, bool, str]] = {}

    state, r_items, r_links, f_vers = assert_board_invariants(store, board_id)
    for _ in range(400):
        # Mix fresh operations with deliberate replays of previously accepted payloads.
        if seen and rng.random() < 0.15:
            op_id = rng.choice(list(seen))
            actor_id, verified, raw_op = seen[op_id]
            actor = (
                rng.choice(actors)
                if rng.random() < 0.25
                else {"id": actor_id, "role": "editor", "verified": verified}
            )
            operation = json.loads(raw_op)
        else:
            actor = rng.choice(actors)
            op_id = rng.choice(op_pool)
            kind, fields = _random_operation(rng, state, items_pool, links_pool, threads_pool)
            operation = {"op_id": op_id, "kind": kind, **fields}

        canonical = json.dumps(operation, ensure_ascii=True, allow_nan=False, sort_keys=True)
        fingerprint = (actor["id"], actor["verified"], canonical)
        before_rev = state["revision"]

        try:
            after = store.apply(board_id, actor, operation)
        except BoardError:
            assert store.get_board(board_id)["revision"] == before_rev
            state, r_items, r_links, f_vers = assert_board_invariants(
                store,
                board_id,
                prev_retired_items=r_items,
                prev_retired_links=r_links,
                prev_field_versions=f_vers,
            )
            continue

        if op_id in seen:
            assert seen[op_id] == fingerprint
            assert after["revision"] == before_rev
        else:
            assert after["revision"] == before_rev + 1
            op_kind = operation["kind"]
            if op_kind == "item_edit":
                before_item = next(
                    item for item in state["items"] if item["id"] == operation["item_id"]
                )
                assert all(
                    before_item["versions"][field] == version
                    for field, version in operation["expected"].items()
                )
            elif op_kind in {"item_remove", "board_rename"}:
                assert operation["expected_revision"] == before_rev
            seen[op_id] = fingerprint

        state, r_items, r_links, f_vers = assert_board_invariants(
            store,
            board_id,
            prev_retired_items=r_items,
            prev_retired_links=r_links,
            prev_field_versions=f_vers,
        )

    assert state["revision"] == len(seen) <= len(op_pool)


def test_concurrent_field_cas_and_retry_threads_preserve_invariants(tmp_path):
    db_path = tmp_path / "boards.sqlite3"
    first, second = BoardStore(db_path), BoardStore(db_path)
    board_id = first.create_board("Concurrent")["id"]
    created = act(first, board_id, EDITOR, "item_add", item={"id": "card"})
    versions = created["items"][0]["versions"]

    # Competing writes to the same field with one expected version allow one winner.
    competing = [
        {
            "op_id": f"race-{idx}",
            "kind": "item_edit",
            "item_id": "card",
            "patch": {"title": f"Winner {idx}"},
            "expected": {"title": versions["title"]},
        }
        for idx in range(4)
    ]

    def try_apply(store, actor, op):
        try:
            return ("ok", store.apply(board_id, actor, op))
        except BoardConflict as exc:
            return ("conflict", exc.current["revision"])

    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(
            pool.map(
                lambda pair: try_apply(pair[0], EDITOR, pair[1]),
                [(first if i % 2 == 0 else second, competing[i]) for i in range(4)],
            )
        )
    assert [tag for tag, _ in outcomes].count("ok") == 1
    assert [tag for tag, _ in outcomes].count("conflict") == 3

    # Disjoint field updates from four concurrent writers all commit cleanly.
    latest = first.get_board(board_id)
    v = latest["items"][0]["versions"]
    disjoint = [
        ("op-d-title", {"title": "Final title"}, {"title": v["title"]}),
        ("op-d-text", {"text": "Final body"}, {"text": v["text"]}),
        ("op-d-x", {"x": 111}, {"x": v["x"]}),
        ("op-d-y", {"y": 222}, {"y": v["y"]}),
    ]
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(
            pool.map(
                lambda pair: pair[0].apply(
                    board_id,
                    EDITOR if pair[1] % 2 == 0 else ADMIN,
                    {
                        "op_id": pair[2][0],
                        "kind": "item_edit",
                        "item_id": "card",
                        "patch": pair[2][1],
                        "expected": pair[2][2],
                    },
                ),
                [(first if i % 2 == 0 else second, i, item) for i, item in enumerate(disjoint)],
            )
        )
    assert len(results) == 4
    current = second.get_board(board_id)["items"][0]
    assert (current["title"], current["text"], current["x"], current["y"]) == (
        "Final title",
        "Final body",
        111,
        222,
    )

    # Concurrent identical retries of the same op_id record only one change row.
    retry_op = {"op_id": "op-retry-all", "kind": "item_add", "item": {"id": "card-2"}}
    before_count = len(first.changes(board_id, 0))
    with ThreadPoolExecutor(max_workers=4) as pool:
        replays = list(
            pool.map(
                lambda s: s.apply(board_id, EDITOR, retry_op),
                [first, second, first, second],
            )
        )
    assert len(replays) == 4
    assert len(first.changes(board_id, 0)) == before_count + 1
    assert_board_invariants(first, board_id)
