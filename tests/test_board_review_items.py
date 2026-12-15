from uuid import uuid4

from spec_workbench.board_workspace import Reply, Workspace

AUTHOR = {"id": "writer", "role": "editor", "verified": False}
REVIEWER = {"id": "reviewer", "role": "member", "verified": True}
OWNER = {"id": "owner", "role": "editor", "verified": True}


def board_items(*ids):
    return [
        {
            "id": item_id,
            "kind": "card",
            "title": f"Item {item_id}",
            "text": "Steps",
            "x": 40 * index,
            "y": 60,
            "width": 235,
            "height": 148,
        }
        for index, item_id in enumerate(ids)
    ]


def call(workspace, method, path, actor, body=None):
    reply = workspace.handle(method, path, {}, actor, body)
    return reply.value if isinstance(reply, Reply) else reply


def setup(tmp_path):
    workspace = Workspace(tmp_path / ".spec-workbench" / "boards.sqlite3")
    study = call(
        workspace,
        "POST",
        "/api/boards",
        {"id": "owner", "role": "admin", "verified": True},
        {"title": "Study A"},
    )
    for item in board_items("first", "second", "third"):
        call(
            workspace,
            "POST",
            f"/api/boards/{study['id']}/ops",
            AUTHOR,
            {"op_id": uuid4().hex, "kind": "item_add", "item": item},
        )
    return workspace, study["id"]


def brief(workspace, board_id, items, **changes):
    return call(
        workspace,
        "POST",
        f"/api/boards/{board_id}/reviews",
        AUTHOR,
        {
            "title": "Verify outcome",
            "objective": "Decide whether the method holds.",
            "rationale": "One reviewer at a time.",
            "owner": OWNER["id"],
            "results": "Compare against the held-out cohort.",
            "review_kind": "design",
            "reviewers": [REVIEWER["id"]],
            "item_ids": items,
            "expected_revision": workspace.boards.get_board(board_id)["revision"],
            **changes,
        },
    )


def payload(workspace, board_id):
    return call(workspace, "GET", f"/api/boards/{board_id}", AUTHOR)


def approve(workspace, state):
    store = workspace.reviews
    for check in state["snapshot"]["checklist"]:
        store.apply(
            state["id"],
            REVIEWER,
            {"kind": "judge", "op_id": uuid4().hex, "check_id": check["id"], "passed": True},
        )
    approved = store.apply(
        state["id"], REVIEWER, {"kind": "approve", "op_id": uuid4().hex, "digest": state["digest"]}
    )
    assert approved["status"] == "approved"


def test_board_payload_lists_the_open_review_pinned_item_ids(tmp_path):
    workspace, board_id = setup(tmp_path)
    state = brief(workspace, board_id, ["first", "third"])
    open_reviews = payload(workspace, board_id)["open_reviews"]
    assert open_reviews == [
        {
            "id": state["id"],
            "title": "Verify outcome",
            "status": "open",
            "item_ids": ["first", "third"],
            "blocked": False,
        }
    ]
    assert len(payload(workspace, board_id)["items"]) == 3


def test_blocked_review_is_flagged_until_every_blocker_is_resolved(tmp_path):
    workspace, board_id = setup(tmp_path)
    state = brief(workspace, board_id, ["second"])
    workspace.reviews.apply(
        state["id"],
        REVIEWER,
        {
            "kind": "block",
            "op_id": uuid4().hex,
            "blocker_id": "cohort",
            "check_id": "coherence",
            "body": "Check the exclusions.",
        },
    )
    assert payload(workspace, board_id)["open_reviews"][0]["blocked"] is True
    workspace.reviews.apply(
        state["id"],
        OWNER,
        {"kind": "respond", "op_id": uuid4().hex, "blocker_id": "cohort", "body": "Excluded."},
    )
    assert payload(workspace, board_id)["open_reviews"][0]["blocked"] is True
    workspace.reviews.apply(
        state["id"],
        REVIEWER,
        {"kind": "resolve", "op_id": uuid4().hex, "blocker_id": "cohort", "body": "Verified."},
    )
    assert payload(workspace, board_id)["open_reviews"][0]["blocked"] is False


def test_multiple_open_reviews_are_all_surfaced(tmp_path):
    workspace, board_id = setup(tmp_path)
    older = brief(workspace, board_id, ["first"])
    newer = brief(workspace, board_id, ["second", "third"])

    open_reviews = payload(workspace, board_id)["open_reviews"]

    assert {review["id"] for review in open_reviews} == {older["id"], newer["id"]}
    assert {tuple(review["item_ids"]) for review in open_reviews} == {
        ("first",),
        ("second", "third"),
    }


def test_approved_reviews_do_not_surface_as_board_review_items(tmp_path):
    workspace, board_id = setup(tmp_path)
    state = brief(workspace, board_id, ["first"])
    approve(workspace, state)
    assert payload(workspace, board_id)["open_reviews"] == []
    assert (
        call(workspace, "GET", f"/api/boards/{board_id}/reviews", AUTHOR)["reviews"][0]["status"]
        == "approved"
    )


def test_board_without_reviews_has_no_review_items(tmp_path):
    workspace, board_id = setup(tmp_path)
    assert payload(workspace, board_id)["open_reviews"] == []
