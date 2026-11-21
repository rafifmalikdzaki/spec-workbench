"""State-machine checks for the design-review lifecycle.

These tests guard the promises of src/spec_workbench/board_reviews.py under
arbitrary operation orders: role guards, the blocker lifecycle, approval
preconditions, the terminal approved state, and idempotent operation receipts.
The companion TLA+ model in skills/verify-board-reviews/model explores the same
orders with a model checker. See skills/verify-board-reviews/SKILL.md.
"""

import random
from uuid import uuid4

import pytest

from spec_workbench.board_reviews import (
    ReviewConflict,
    ReviewError,
    ReviewForbidden,
    ReviewStore,
)

AUTHOR = {"id": "writer", "role": "editor", "verified": False}
OWNER = {"id": "owner", "role": "editor", "verified": True}
REVIEWER = {"id": "reviewer", "role": "member", "verified": True}
PEER = {"id": "peer", "role": "member", "verified": True}
OUTSIDER = {"id": "stranger", "role": "admin", "verified": False}
REVIEWERS = [REVIEWER["id"], PEER["id"]]


def board():
    return {
        "id": "study-board",
        "title": "Study A",
        "revision": 3,
        "items": [{"id": "pinned", "kind": "note", "title": "Method", "text": "draft"}],
        "links": [],
        "threads": [],
        "references": {},
    }


def payload(**changes):
    return {
        "title": "Verify outcome",
        "objective": "Check the design.",
        "owner": OWNER["id"],
        "results": "Compare against the held-out cohort.",
        "reviewers": REVIEWERS,
        "item_ids": ["pinned"],
        "review_kind": "design",
        **changes,
    }


def open_store(tmp_path):
    store = ReviewStore(tmp_path / "reviews.sqlite3")
    state = store.create_review(board(), AUTHOR, payload(expected_revision=3))
    return store, state


def act(store, state, actor, kind, op_id=None, **fields):
    operation = {"kind": kind, "op_id": op_id or uuid4().hex, **fields}
    return store.apply(state["id"], actor, operation)


def check_ids(state):
    return [check["id"] for check in state["snapshot"]["checklist"]]


def passed_checks(state, actor_id):
    return {
        judgment["check_id"]
        for judgment in state["judgments"]
        if judgment["actor"]["id"] == actor_id and judgment["passed"]
    }


def assert_invariants(store, review_id):
    """The promises of the review state machine, checked after every step."""
    state = store.get_review(review_id)
    snapshot = state["snapshot"]
    allowed = set(snapshot["reviewers"])
    author = snapshot["author"]["id"]

    # Only assigned reviewers other than the author can approve.
    assert {approval["actor"]["id"] for approval in state["approvals"]} <= allowed - {author}

    # A resolved blocker was responded to by the owner and verified by a
    # different assigned reviewer.
    for blocker in state["blockers"]:
        if blocker["resolution"]:
            assert blocker["response"]["actor"]["id"] == snapshot["owner"]
            assert blocker["resolution"]["actor"]["id"] in allowed - {author}
            assert blocker["resolution"]["actor"]["id"] != blocker["response"]["actor"]["id"]
        if blocker["response"]:
            assert blocker["response"]["actor"]["id"] == snapshot["owner"]

    # Approval implies the approver passed the whole pinned checklist and every
    # opened blocker was resolved first.
    if state["status"] == "approved":
        assert state["approvals"]
        for approval in state["approvals"]:
            assert set(check_ids(state)) <= passed_checks(state, approval["actor"]["id"])
            assert approval["digest"] == state["digest"]
        assert all(blocker["resolution"] for blocker in state["blockers"])
    return state


def test_guard_matrix_over_operation_orders(tmp_path):
    store, state = open_store(tmp_path)
    checks = check_ids(state)

    # Outsiders and the author cannot judge, block, resolve, or approve.
    for actor in (OUTSIDER, AUTHOR):
        for kind, fields in (
            ("judge", {"check_id": checks[0], "passed": True}),
            ("block", {"blocker_id": "b", "check_id": checks[0], "body": "x"}),
            ("resolve", {"blocker_id": "b", "body": "x"}),
            ("approve", {"digest": state["digest"]}),
        ):
            with pytest.raises(ReviewForbidden):
                act(store, state, actor, kind, **fields)

    # Only the owner may respond.
    act(store, state, REVIEWER, "block", blocker_id="b", check_id=checks[0], body="Check this.")
    # An open blocker rejects approval before the checklist is even considered.
    with pytest.raises(ReviewConflict, match="Resolve all blockers"):
        act(store, state, REVIEWER, "approve", digest=state["digest"])
    with pytest.raises(ReviewForbidden):
        act(store, state, REVIEWER, "respond", blocker_id="b", body="no")
    with pytest.raises(ReviewConflict, match="owner response"):
        act(store, state, REVIEWER, "resolve", blocker_id="b", body="no response yet")

    # A blocker cannot be responded to twice, and only a reviewer can resolve.
    # (The owner is never an assigned reviewer, so self-resolution is already
    # excluded by the role guard; _resolve re-checks it defensively.)
    act(store, state, OWNER, "respond", blocker_id="b", body="handled")
    with pytest.raises(ReviewConflict, match="already awaiting review"):
        act(store, state, OWNER, "respond", blocker_id="b", body="again")
    with pytest.raises(ReviewForbidden, match="assigned reviewer"):
        act(store, state, OWNER, "resolve", blocker_id="b", body="self")
    act(store, state, PEER, "resolve", blocker_id="b", body="verified")
    with pytest.raises(ReviewConflict, match="already resolved"):
        act(store, state, OWNER, "respond", blocker_id="b", body="late")

    # Approval needs the full checklist passed and the right digest.
    with pytest.raises(ReviewConflict, match="checklist"):
        act(store, state, REVIEWER, "approve", digest=state["digest"])
    with pytest.raises(ReviewConflict, match="digest"):
        act(store, state, REVIEWER, "approve", digest="wrong")
    for check in checks:
        act(store, state, REVIEWER, "judge", check_id=check, passed=True)
    approved = act(store, state, REVIEWER, "approve", digest=state["digest"])
    assert approved["status"] == "approved"

    # Approved is terminal for every state-changing kind except comment/approve.
    terminal = (
        (REVIEWER, "judge", {"check_id": checks[0], "passed": False}),
        (REVIEWER, "block", {"blocker_id": "late", "check_id": checks[0], "body": "x"}),
        (OWNER, "respond", {"blocker_id": "b", "body": "x"}),
        (REVIEWER, "resolve", {"blocker_id": "b", "body": "x"}),
    )
    for actor, kind, fields in terminal:
        with pytest.raises(ReviewConflict, match="review is approved"):
            act(store, state, actor, kind, **fields)
    comment = act(store, state, OUTSIDER, "comment", body="noted")
    assert comment["status"] == "approved"
    assert_invariants(store, state["id"])


def test_operation_receipts_replay_and_misuse(tmp_path):
    store, state = open_store(tmp_path)
    operation = {"kind": "comment", "op_id": "fixed-op", "body": "hello"}
    first = act(store, state, PEER, **{"kind": "comment", "op_id": "fixed-op", "body": "hello"})
    # Replaying the same operation id with the same content is a no-op.
    replay = store.apply(state["id"], PEER, operation)
    assert replay["revision"] == first["revision"]
    assert len(replay["comments"]) == 1
    # The same operation id with different content is rejected.
    with pytest.raises(ReviewConflict, match="already used"):
        store.apply(state["id"], PEER, operation | {"body": "different"})
    # A different actor cannot reuse the id either.
    with pytest.raises(ReviewConflict, match="already used"):
        store.apply(state["id"], REVIEWER, operation)
    assert_invariants(store, state["id"])


def test_generated_operation_sequences_preserve_invariants(tmp_path):
    """Replay seeded random operation orders against the real store."""
    store, state = open_store(tmp_path)
    checks = check_ids(state)
    rng = random.Random(20261121)
    op_pool = [f"o{index}" for index in range(8)]
    actors = [AUTHOR, OWNER, REVIEWER, PEER, OUTSIDER]
    seen: dict[str, tuple] = {}

    for _ in range(300):
        actor = rng.choice(actors)
        kind = rng.choice(["comment", "judge", "block", "respond", "resolve", "approve"])
        op_id = rng.choice(op_pool)
        if kind == "comment":
            fields = {"body": rng.choice(["a", "b"])}
        elif kind == "judge":
            fields = {"check_id": rng.choice(checks), "passed": rng.random() < 0.7}
            if not fields["passed"]:
                fields["reason"] = "needs work"
        elif kind == "block":
            fields = {
                "blocker_id": rng.choice(["b1", "b2"]),
                "check_id": rng.choice(checks),
                "body": "x",
            }
        elif kind in ("respond", "resolve"):
            fields = {"blocker_id": rng.choice(["b1", "b2"]), "body": rng.choice(["y", "z"])}
        else:
            fields = {"digest": state["digest"] if rng.random() < 0.9 else "wrong"}
        fingerprint = (actor["id"], kind, tuple(sorted(fields.items())))
        before = store.get_review(state["id"])["revision"]
        try:
            after = act(store, state, actor, kind, op_id=op_id, **fields)
        except ReviewError:
            # Rejections leave no receipt behind, so the id stays reusable.
            assert store.get_review(state["id"])["revision"] == before
            assert_invariants(store, state["id"])
            continue
        if op_id in seen:
            # A receipt hit only replays the identical fingerprint as a no-op.
            assert seen[op_id] == fingerprint
            assert after["revision"] == before
        else:
            seen[op_id] = fingerprint
        assert_invariants(store, state["id"])

    # Every operation id was consumed at most once, so the revision is bounded.
    final = store.get_review(state["id"])
    assert final["revision"] <= len(op_pool) + 1
