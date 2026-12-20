"""Parity checks for the catalog-backed review service against ``ReviewStore``."""

import copy
import json
from datetime import UTC, datetime, timedelta

import pytest

from spec_workbench import board_review_state
from spec_workbench import board_reviews as board_reviews_module
from spec_workbench import review_service as review_service_module
from spec_workbench.board_reviews import (
    ReviewConflict,
    ReviewError,
    ReviewForbidden,
    ReviewInvalid,
    ReviewNotFound,
    ReviewStore,
)
from spec_workbench.boards import BoardStore
from spec_workbench.design import digest as snapshot_digest
from spec_workbench.migration import migrate
from spec_workbench.review_service import ReviewCorrupted, ReviewService

AUTHOR = {"id": "writer", "role": "editor", "verified": False}
OWNER = {"id": "owner", "role": "editor", "verified": True}
REVIEWER = {"id": "reviewer", "role": "member", "verified": True}
PEER = {"id": "peer", "role": "member", "verified": True}
OUTSIDER = {"id": "stranger", "role": "admin", "verified": False}
REVIEWERS = [REVIEWER["id"], PEER["id"]]


class FrozenClock:
    """Deterministic `_time` replacement shared by the legacy and service stores."""

    def __init__(self):
        self.ticks = 0

    def __call__(self):
        self.ticks += 1
        moment = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=self.ticks)
        return moment.isoformat()

    def reset(self):
        self.ticks = 0


@pytest.fixture
def clock(monkeypatch):
    frozen = FrozenClock()
    for module in (board_reviews_module, board_review_state, review_service_module):
        monkeypatch.setattr(module, "_time", frozen)
    return frozen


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


def normalize(value, *review_ids):
    """Replace generated review ids with one placeholder, leaving timestamps to the clock."""
    if isinstance(value, str) and value in review_ids:
        return "<review-id>"
    if isinstance(value, dict):
        return {key: normalize(item, *review_ids) for key, item in value.items()}
    if isinstance(value, list):
        return [normalize(item, *review_ids) for item in value]
    if isinstance(value, tuple):
        return tuple(normalize(item, *review_ids) for item in value)
    return value


def run_lifecycle(store):
    created = store.create_review(board(), AUTHOR, payload(expected_revision=3))
    review_id = created["id"]
    digest_value = created["digest"]
    checks = [check["id"] for check in created["snapshot"]["checklist"]]
    outcomes = [("create", ("ok", normalize(created, review_id), None))]
    steps = [
        ("unknown-kind", REVIEWER, {"kind": "bogus", "op_id": "step-unknown", "body": "x"}),
        (
            "outsider-judge",
            OUTSIDER,
            {
                "kind": "judge",
                "op_id": "step-outsider-judge",
                "check_id": checks[0],
                "passed": True,
            },
        ),
        (
            "author-judge",
            AUTHOR,
            {"kind": "judge", "op_id": "step-author-judge", "check_id": checks[0], "passed": True},
        ),
        (
            "outsider-block",
            OUTSIDER,
            {
                "kind": "block",
                "op_id": "step-outsider-block",
                "blocker_id": "b",
                "check_id": checks[0],
                "body": "x",
            },
        ),
        (
            "author-approve",
            AUTHOR,
            {"kind": "approve", "op_id": "step-author-approve", "digest": digest_value},
        ),
        (
            "reviewer-block",
            REVIEWER,
            {
                "kind": "block",
                "op_id": "step-block",
                "blocker_id": "b",
                "check_id": checks[0],
                "body": "Check this.",
            },
        ),
        (
            "approve-with-open-blocker",
            REVIEWER,
            {"kind": "approve", "op_id": "step-approve-open", "digest": digest_value},
        ),
        (
            "reviewer-respond",
            REVIEWER,
            {"kind": "respond", "op_id": "step-reviewer-respond", "blocker_id": "b", "body": "no"},
        ),
        (
            "outsider-comment",
            OUTSIDER,
            {"kind": "comment", "op_id": "step-outsider-comment", "body": "noted early"},
        ),
        (
            "owner-respond",
            OWNER,
            {"kind": "respond", "op_id": "step-respond", "blocker_id": "b", "body": "handled"},
        ),
        (
            "owner-respond-again",
            OWNER,
            {"kind": "respond", "op_id": "step-respond-again", "blocker_id": "b", "body": "again"},
        ),
        (
            "owner-resolve",
            OWNER,
            {"kind": "resolve", "op_id": "step-owner-resolve", "blocker_id": "b", "body": "self"},
        ),
        (
            "peer-resolve",
            PEER,
            {"kind": "resolve", "op_id": "step-resolve", "blocker_id": "b", "body": "verified"},
        ),
        (
            "owner-respond-after-resolved",
            OWNER,
            {"kind": "respond", "op_id": "step-respond-late", "blocker_id": "b", "body": "late"},
        ),
        (
            "approve-wrong-digest",
            REVIEWER,
            {"kind": "approve", "op_id": "step-approve-wrong", "digest": "wrong"},
        ),
        (
            "approve-before-checklist",
            REVIEWER,
            {"kind": "approve", "op_id": "step-approve-early", "digest": digest_value},
        ),
    ]
    for index, check_id in enumerate(checks):
        steps.append(
            (
                f"judge-pass-{index}",
                REVIEWER,
                {
                    "kind": "judge",
                    "op_id": f"step-judge-{index}",
                    "check_id": check_id,
                    "passed": True,
                },
            )
        )
    steps.extend(
        [
            (
                "outsider-judge-after-passes",
                OUTSIDER,
                {
                    "kind": "judge",
                    "op_id": "step-outsider-judge-late",
                    "check_id": checks[0],
                    "passed": True,
                },
            ),
            (
                "reviewer-approve",
                REVIEWER,
                {"kind": "approve", "op_id": "step-approve", "digest": digest_value},
            ),
            (
                "terminal-judge",
                REVIEWER,
                {
                    "kind": "judge",
                    "op_id": "step-terminal-judge",
                    "check_id": checks[0],
                    "passed": False,
                    "reason": "needs work",
                },
            ),
            (
                "terminal-block",
                REVIEWER,
                {
                    "kind": "block",
                    "op_id": "step-terminal-block",
                    "blocker_id": "late",
                    "check_id": checks[0],
                    "body": "x",
                },
            ),
            (
                "terminal-respond",
                OWNER,
                {
                    "kind": "respond",
                    "op_id": "step-terminal-respond",
                    "blocker_id": "b",
                    "body": "x",
                },
            ),
            (
                "terminal-resolve",
                REVIEWER,
                {
                    "kind": "resolve",
                    "op_id": "step-terminal-resolve",
                    "blocker_id": "b",
                    "body": "x",
                },
            ),
            (
                "comment-after-approval",
                OUTSIDER,
                {"kind": "comment", "op_id": "step-comment-approved", "body": "noted"},
            ),
            (
                "approve-again-same-reviewer",
                REVIEWER,
                {"kind": "approve", "op_id": "step-approve-again", "digest": digest_value},
            ),
            (
                "peer-approve-after-approval",
                PEER,
                {"kind": "approve", "op_id": "step-peer-approve", "digest": digest_value},
            ),
        ]
    )
    for label, actor, operation in steps:
        error = None
        try:
            store.apply(review_id, actor, copy.deepcopy(operation))
        except ReviewError as exc:
            error = (
                type(exc).__name__,
                str(exc),
                normalize(getattr(exc, "current", None), review_id),
            )
        current = store.get_review(review_id)
        outcome = ("ok", normalize(current, review_id), None) if error is None else ("error", error)
        outcomes.append((label, outcome))
    return outcomes, store.get_review(review_id)


def test_lifecycle_parity_with_review_store(tmp_path, clock):
    legacy = ReviewStore(tmp_path / "legacy.sqlite3")
    service = ReviewService(tmp_path / "service")

    clock.reset()
    legacy_outcomes, legacy_final = run_lifecycle(legacy)
    clock.reset()
    service_outcomes, service_final = run_lifecycle(service)

    assert service_outcomes == legacy_outcomes
    assert service_final["status"] == "approved"
    assert len(service_final["approvals"]) == 1


def test_create_guards_match_review_store(tmp_path, clock):
    stores = (ReviewStore(tmp_path / "legacy.sqlite3"), ReviewService(tmp_path / "service"))
    for store in stores:
        with pytest.raises(ReviewForbidden, match="Only editors"):
            store.create_review(board(), REVIEWER, payload(expected_revision=3))
        with pytest.raises(ReviewConflict, match="board changed") as raised:
            store.create_review(board(), AUTHOR, payload(expected_revision=99))
        assert raised.value.current == board()


def test_create_and_apply_receipts_replay_across_service_instances(tmp_path, clock):
    directory = tmp_path / "service"
    service = ReviewService(directory)
    request = payload(expected_revision=3, op_id="create-once")
    created = service.create_review(board(), AUTHOR, copy.deepcopy(request))

    reopened = ReviewService(directory)
    assert reopened.create_review(board(), AUTHOR, copy.deepcopy(request)) == created
    assert [state["id"] for state in reopened.list_states("study-board")] == [created["id"]]
    with pytest.raises(ReviewConflict, match="already used") as raised:
        reopened.create_review(board(), AUTHOR, request | {"title": "Different intent"})
    assert raised.value.current == created
    other_editor = {"id": "editor-two", "role": "editor", "verified": True}
    with pytest.raises(ReviewConflict, match="already used"):
        reopened.create_review(board(), other_editor, copy.deepcopy(request))

    operation = {"kind": "comment", "op_id": "fixed-op", "body": "hello"}
    first = reopened.apply(created["id"], PEER, copy.deepcopy(operation))
    again = ReviewService(directory)
    assert again.apply(created["id"], PEER, copy.deepcopy(operation)) == first
    assert again.get_review(created["id"])["revision"] == 1
    assert len(again.get_review(created["id"])["comments"]) == 1
    with pytest.raises(ReviewConflict, match="already used") as raised:
        again.apply(created["id"], PEER, operation | {"body": "different"})
    assert raised.value.current["revision"] == 1
    with pytest.raises(ReviewConflict, match="already used"):
        again.apply(created["id"], REVIEWER, copy.deepcopy(operation))


def test_listing_orders_newest_first_by_creation(tmp_path, clock):
    service = ReviewService(tmp_path / "service")
    created = [
        service.create_review(
            board(), AUTHOR, payload(expected_revision=3, title=f"Review {index}")
        )
        for index in range(3)
    ]
    expected = [state["id"] for state in reversed(created)]
    assert [state["id"] for state in service.list_states("study-board")] == expected
    assert [summary["id"] for summary in service.list_reviews("study-board")] == expected
    assert service.list_states("other-board") == []
    with pytest.raises(ReviewInvalid):
        service.list_states("not a board")


def test_export_parity(tmp_path, clock):
    legacy = ReviewStore(tmp_path / "legacy.sqlite3")
    service = ReviewService(tmp_path / "service")

    def approved_export(store):
        state = store.create_review(board(), AUTHOR, payload(expected_revision=3))
        for index, check in enumerate(state["snapshot"]["checklist"]):
            store.apply(
                state["id"],
                REVIEWER,
                {
                    "kind": "judge",
                    "op_id": f"export-judge-{index}",
                    "check_id": check["id"],
                    "passed": True,
                },
            )
        store.apply(
            state["id"],
            REVIEWER,
            {"kind": "approve", "op_id": "export-approve", "digest": state["digest"]},
        )
        return state["id"]

    clock.reset()
    legacy_id = approved_export(legacy)
    clock.reset()
    service_id = approved_export(service)

    legacy_json = legacy.export(legacy_id, "json")
    service_json = service.export(service_id, "json")
    assert normalize(service_json, service_id) == normalize(legacy_json, legacy_id)
    assert service.export(service_id, "markdown").replace(service_id, "<review-id>") == (
        legacy.export(legacy_id, "markdown").replace(legacy_id, "<review-id>")
    )
    with pytest.raises(ReviewInvalid, match="Export format"):
        service.export(service_id, "yaml")


EDITOR = {"id": "Lin", "role": "editor", "verified": True}


def migration_payload(op_id, title="Verify outcome"):
    return {
        "op_id": op_id,
        "title": title,
        "objective": "Evaluate whether batching changes the outcome.",
        "rationale": "Avoid leakage during analysis.",
        "owner": "owner",
        "results": "Compare against a held-out cohort.",
        "reviewers": [REVIEWER["id"]],
        "item_ids": ["cohort"],
        "checklist": ["Record the cohort lock."],
        "review_kind": "design",
    }


def test_migrated_reviews_open_replay_and_extend_in_service(tmp_path, clock):
    legacy_path = tmp_path / "legacy" / "boards.sqlite3"
    boards = BoardStore(legacy_path)
    reviews = ReviewStore(legacy_path)
    study = boards.create_board("Study A")
    boards.apply(
        study["id"],
        EDITOR,
        {"op_id": "op-1", "kind": "item_add", "item": {"id": "cohort", "kind": "card", "x": 40}},
    )
    board_snapshot = boards.get_board(study["id"])

    first_payload = migration_payload("create-1")
    first = reviews.create_review(board_snapshot, EDITOR, copy.deepcopy(first_payload))
    migrated_comment = {
        "kind": "comment",
        "op_id": "migrated-comment",
        "body": "Clear.",
        "item_id": "cohort",
    }
    reviews.apply(first["id"], REVIEWER, copy.deepcopy(migrated_comment))

    second_payload = migration_payload("create-2", title="Second review")
    second = reviews.create_review(board_snapshot, EDITOR, copy.deepcopy(second_payload))
    reviews.apply(
        second["id"],
        REVIEWER,
        {
            "kind": "block",
            "op_id": "migrated-block",
            "blocker_id": "b1",
            "check_id": "objective",
            "body": "Name the owner.",
        },
    )

    destination = tmp_path / "store"
    report = migrate(legacy_path, destination, apply=True)
    assert report.status == "applied" and report.verified

    legacy_states = reviews.list_states(study["id"])
    service = ReviewService(destination)
    assert [state["id"] for state in service.list_states(study["id"])] == [
        state["id"] for state in legacy_states
    ]
    assert service.list_states(study["id"]) == legacy_states
    assert [summary["id"] for summary in service.list_reviews(study["id"])] == [
        state["id"] for state in legacy_states
    ]

    migrated_first = service.get_review(first["id"])
    assert migrated_first == reviews.get_review(first["id"])
    assert migrated_first["digest"] == snapshot_digest(migrated_first["snapshot"])

    replayed_create = service.create_review(board_snapshot, EDITOR, copy.deepcopy(first_payload))
    assert replayed_create == migrated_first
    replayed = service.apply(first["id"], REVIEWER, copy.deepcopy(migrated_comment))
    assert replayed == migrated_first
    assert replayed["revision"] == migrated_first["revision"]
    with pytest.raises(ReviewConflict, match="already used") as raised:
        service.apply(first["id"], REVIEWER, migrated_comment | {"body": "Different."})
    assert raised.value.current == migrated_first

    extended = service.apply(
        second["id"],
        REVIEWER,
        {"kind": "comment", "op_id": "post-migration-comment", "body": "After migration."},
    )
    assert extended["revision"] == reviews.get_review(second["id"])["revision"] + 1
    assert extended["comments"][-1]["body"] == "After migration."
    assert ReviewService(destination).get_review(second["id"]) == extended


def test_tampered_state_object_is_a_typed_error_on_get(tmp_path, clock):
    service = ReviewService(tmp_path / "service")
    created = service.create_review(board(), AUTHOR, payload(expected_revision=3))
    with pytest.raises(ReviewNotFound):
        service.get_review("missing")

    with service.catalog.read() as db:
        manifest_digest = service.catalog.ref(db, f"review:{created['id']}")
    manifest = json.loads(service.objects.get(manifest_digest))
    state_path = service.objects.path_for(manifest["parts"]["state"]["digest"])
    state_path.write_bytes(b"tampered")

    with pytest.raises(ReviewCorrupted, match="not stored intact"):
        service.get_review(created["id"])
