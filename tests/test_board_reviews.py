from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest

from spec_workbench.board_reviews import (
    DEFAULT_CHECKS,
    ReviewConflict,
    ReviewForbidden,
    ReviewInvalid,
    ReviewNotFound,
    ReviewStore,
)

AUTHOR = {"id": "writer", "role": "editor", "verified": False}
REVIEWER = {"id": "reviewer", "role": "member", "verified": True}
PEER = {"id": "peer", "role": "member", "verified": True}
OWNER = {"id": "owner", "role": "editor", "verified": True}


def board():
    return {
        "id": "study-board",
        "title": "Study A",
        "revision": 7,
        "items": [
            {"id": "pinned", "kind": "mermaid", "title": "Method", "text": "flowchart LR; A-->B"},
            {"id": "other", "kind": "note", "title": "Unselected", "text": "Unselected draft"},
        ],
        "links": [{"id": "outside", "from": "pinned", "to": "other", "label": "outside selection"}],
        "threads": [
            {
                "id": "thread",
                "item_id": "pinned",
                "resolved": True,
                "comments": [{"body": "Private board comment"}],
            },
        ],
        "references": {
            "method": {"kind": "mermaid", "path": "method.mmd", "source": "private source"}
        },
    }


def payload(**changes):
    return {
        "title": "Verify outcome",
        "objective": "Evaluate whether batching changes outcome.",
        "rationale": "Avoid leakage during analysis.",
        "owner": OWNER["id"],
        "results": "Compare to a held-out cohort.",
        "reviewers": [REVIEWER["id"]],
        "item_ids": ["pinned"],
        "checklist": ["Record the cohort lock."],
        "review_kind": "design",
        **changes,
    }


def act(store, state, actor, kind, **fields):
    return store.apply(state["id"], actor, {"kind": kind, "op_id": uuid4().hex, **fields})


def test_snapshot_selection_and_portable_exports_remain_pinned(tmp_path):
    store = ReviewStore(tmp_path / "board.sqlite3")
    source = board()
    state = store.create_review(source, AUTHOR, payload(expected_revision=7))
    source["items"][0]["text"] = "post-review drift"
    comment = act(store, state, PEER, "comment", body="Private review comment", item_id="pinned")
    assert comment["digest"] == state["digest"]
    assert store.list_reviews("study-board")[0]["board_revision"] == 7
    pinned = store.get_review(state["id"])["snapshot"]["board"]
    assert [item["id"] for item in pinned["items"]] == ["pinned"]
    assert pinned["links"] == []
    assert pinned["items"][0]["text"] == "flowchart LR; A-->B"

    exported = store.export(state["id"], "json")
    assert exported["digest"] == state["digest"]
    assert exported["references"] == {"method": {"kind": "mermaid", "path": "method.mmd"}}
    assert exported["threads"] == [{"id": "thread", "item_id": "pinned", "resolved": True}]
    markdown = store.export(state["id"], "markdown")
    assert "# Verify outcome" in markdown and state["digest"] in markdown
    assert "Record the cohort lock." in markdown
    assert "Private" not in str(exported) and "Private" not in markdown
    assert "Unselected draft" not in markdown
    assert "post-review drift" not in markdown


def test_pinned_review_requires_roles_checklist_resolution_and_matching_digest(tmp_path):
    store = ReviewStore(tmp_path / "board.sqlite3")
    state = store.create_review(board(), AUTHOR, payload(owner=OWNER["id"]))
    with pytest.raises(ReviewForbidden, match="assigned reviewer"):
        act(store, state, AUTHOR, "approve", digest=state["digest"])
    with pytest.raises(ReviewConflict, match="checklist"):
        act(store, state, REVIEWER, "approve", digest=state["digest"])
    for check in state["snapshot"]["checklist"]:
        act(store, state, REVIEWER, "judge", check_id=check["id"], passed=True)
    act(
        store,
        state,
        REVIEWER,
        "block",
        blocker_id="cohort",
        check_id="coherence",
        body="Check exclusions.",
    )
    with pytest.raises(ReviewConflict, match="Resolve all blockers"):
        act(store, state, REVIEWER, "approve", digest=state["digest"])
    with pytest.raises(ReviewConflict, match="owner response"):
        act(store, state, REVIEWER, "resolve", blocker_id="cohort", body="Resolved.")
    with pytest.raises(ReviewForbidden, match="named owner"):
        act(store, state, PEER, "respond", blocker_id="cohort", body="Excluded overlap.")
    act(store, state, OWNER, "respond", blocker_id="cohort", body="Private owner response")
    act(store, state, REVIEWER, "resolve", blocker_id="cohort", body="Exclusions verified.")
    with pytest.raises(ReviewConflict, match="snapshot digest"):
        act(store, state, REVIEWER, "approve", digest="another-snapshot")
    approved = act(store, state, REVIEWER, "approve", digest=state["digest"])
    assert approved["status"] == "approved"
    assert approved["approvals"][0]["digest"] == state["digest"]
    assert "reviewer · verified account" in store.export(state["id"], "markdown")
    assert "Exclusions verified." in store.export(state["id"], "markdown")
    assert "Private owner response" not in str(store.export(state["id"], "json"))
    with pytest.raises(ReviewConflict, match="review is approved"):
        act(store, state, REVIEWER, "block", blocker_id="late", check_id="coherence", body="Late.")

    next_board = board() | {"revision": 8}
    revision = store.create_review(next_board, AUTHOR, payload(predecessor=state["id"]))
    assert revision["digest"] != state["digest"]
    assert revision["status"] == "open"
    assert revision["approvals"] == []
    assert store.get_review(state["id"])["status"] == "approved"


def test_review_receipts_are_idempotent_under_concurrent_retries(tmp_path):
    location = tmp_path / "board.sqlite3"
    stores = [ReviewStore(location), ReviewStore(location)]
    request = payload(op_id="create-once", expected_revision=7)

    def create(store):
        return store.create_review(board(), AUTHOR, request)

    with ThreadPoolExecutor(max_workers=2) as executor:
        first, second = list(executor.map(create, stores))
    assert first["id"] == second["id"]
    assert len(stores[0].list_reviews("study-board")) == 1
    assert stores[0].create_review(board() | {"revision": 8}, AUTHOR, request) == first
    with pytest.raises(ReviewConflict, match="already used"):
        stores[0].create_review(board(), AUTHOR, request | {"title": "Different intent"})

    operation = {"op_id": "one-comment", "kind": "comment", "body": "Please check the cohort."}
    with ThreadPoolExecutor(max_workers=2) as executor:
        list(executor.map(lambda store: store.apply(first["id"], PEER, operation), stores))
    final = stores[0].get_review(first["id"])
    assert final["revision"] == 1
    assert len(final["comments"]) == len(final["events"]) == 1
    with pytest.raises(ReviewConflict, match="already used"):
        stores[0].apply(first["id"], PEER, operation | {"body": "Different content"})


def test_review_validates_scope_reviewers_and_results_evidence(tmp_path):
    store = ReviewStore(tmp_path / "board.sqlite3")
    with pytest.raises(ReviewNotFound):
        store.get_review("missing")
    with pytest.raises(ReviewForbidden, match="Only editors"):
        store.create_review(board(), PEER, payload())
    with pytest.raises(ReviewConflict, match="board changed"):
        store.create_review(board(), AUTHOR, payload(expected_revision=1))
    with pytest.raises(ReviewInvalid, match="existing board item"):
        store.create_review(board(), AUTHOR, payload(item_ids=["unknown"]))
    with pytest.raises(ReviewInvalid, match="other than"):
        store.create_review(board(), AUTHOR, payload(reviewers=[AUTHOR["id"]]))
    with pytest.raises(ReviewInvalid, match="decision owner"):
        store.create_review(board(), AUTHOR, payload(reviewers=[OWNER["id"]]))
    with pytest.raises(ReviewInvalid, match="evidence reference"):
        store.create_review(board(), AUTHOR, payload(review_kind="results"))

    state = store.create_review(
        board(), AUTHOR, payload(review_kind="results", evidence=["runs/test.json"], checklist=[])
    )
    assert len(state["snapshot"]["checklist"]) == len(DEFAULT_CHECKS)
    assert "## Observed results" in store.export(state["id"], "markdown")
    with pytest.raises(ReviewInvalid, match="pinned snapshot"):
        act(store, state, PEER, "comment", body="Item outside this review.", item_id="other")


def test_hosted_export_adds_deep_links_and_resolved_reference_descriptors(tmp_path):
    store = ReviewStore(tmp_path / "hosted.sqlite3")
    source = board()
    source["public_origin"] = "https://reviews.example.org"
    source["references"] = {
        "artifact:method": {
            "available": True,
            "path": "docs/method.mmd",
            "hash": "artifact-digest",
            "source": "private source body",
        },
        "review:baseline": {"available": True, "digest": "prior-digest", "id": "prior-review"},
        "artifact:missing": {"available": False},
    }
    state = store.create_review(source, AUTHOR, payload())
    exported = store.export(state["id"])
    origin = source["public_origin"]
    assert exported["review_url"] == f"{origin}/?board=study-board&review={state['id']}"
    assert exported["threads"][0]["url"] == f"{origin}/?board=study-board&item=pinned&thread=thread"
    assert exported["references"]["artifact:missing"] == {"available": False}
    markdown = store.export(state["id"], "markdown")
    for detail in (
        "path docs/method.mmd",
        "hash artifact-digest",
        "digest prior-digest",
        "Unavailable when pinned",
        exported["review_url"],
        exported["threads"][0]["url"],
    ):
        assert detail in markdown
    assert "private source body" not in markdown
    assert "Private board comment" not in markdown
