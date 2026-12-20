"""Validation helpers, error types, and board-pinning rules for design reviews."""

from datetime import UTC, datetime
from urllib.parse import urlsplit

from .identifiers import IdentifierError, validate_identifier

DEFAULT_CHECKS = (
    ("objective", "Clear objective"),
    ("coherence", "Coherent idea and workflow"),
    ("ownership", "Named owner"),
    ("verification", "Results with evidence or a verification plan"),
)
REVIEW_ROLES = {"admin", "editor", "member"}


class ReviewError(ValueError):
    pass


class ReviewInvalid(ReviewError):
    pass


class ReviewNotFound(ReviewError):
    pass


class ReviewForbidden(ReviewError):
    pass


class ReviewConflict(ReviewError):
    def __init__(self, message: str, current: dict | None = None):
        super().__init__(message)
        self.current = current


def _mapping(value, label):
    if not isinstance(value, dict):
        raise ReviewInvalid(f"{label} must be an object.")
    return value


def _text(value, label, limit=4000, *, required=True):
    if not isinstance(value, str):
        raise ReviewInvalid(f"{label} must be text.")
    value = value.strip()
    if required and not value:
        raise ReviewInvalid(f"{label} is required.")
    if len(value) > limit or "\0" in value:
        raise ReviewInvalid(f"{label} must be at most {limit} characters.")
    return value


def _id(value, label):
    try:
        return validate_identifier(value, label)
    except IdentifierError as exc:
        raise ReviewInvalid(f"{label} is not a valid identifier.") from exc


def _texts(value, label, *, count=30, limit=1000):
    if not isinstance(value, list) or len(value) > count:
        raise ReviewInvalid(f"{label} must be a list of up to {count} entries.")
    return [_text(entry, label, limit) for entry in value]


def _ids(value, label, *, count=100):
    if not isinstance(value, list) or len(value) > count:
        raise ReviewInvalid(f"{label} must be a list of up to {count} identifiers.")
    ids = [_id(entry, label) for entry in value]
    if len(ids) != len(set(ids)):
        raise ReviewInvalid(f"{label} must not contain duplicate identifiers.")
    return ids


def _actor(value):
    value = _mapping(value, "Actor")
    role = value.get("role")
    verified = value.get("verified")
    if not isinstance(role, str) or role not in REVIEW_ROLES or type(verified) is not bool:
        raise ReviewForbidden("An authorized team member is required.")
    return {"id": _id(value.get("id"), "Actor"), "role": role, "verified": verified}


def _time():
    return datetime.now(UTC).isoformat()


def _public_origin(value):
    if not isinstance(value, str):
        return None
    parts = urlsplit(value)
    if (
        parts.scheme == "https"
        and parts.hostname
        and not parts.username
        and parts.path in {"", "/"}
        and not parts.query
        and not parts.fragment
    ):
        return value.rstrip("/")
    return None


def _pin(board, actor, payload):
    board = _mapping(board, "Board")
    payload = _mapping(payload, "Review")
    board_id = _id(board.get("id"), "Board")
    revision = board.get("revision")
    if payload.get("expected_revision", revision) != revision:
        raise ReviewConflict("The board changed. Refresh and reselect items before pinning.", board)

    items = {item["id"]: item for item in board.get("items", [])}
    selected = _ids(payload.get("item_ids"), "Board items")
    if not selected or not set(selected) <= items.keys():
        raise ReviewInvalid("Select at least one existing board item.")
    links = [
        link
        for link in board.get("links", [])
        if link.get("from") in selected and link.get("to") in selected
    ]
    thread_refs = [
        {"id": thread["id"], "item_id": thread["item_id"], "resolved": bool(thread.get("resolved"))}
        for thread in board.get("threads", [])
        if thread.get("item_id") in selected
    ]
    pinned = {
        "id": board_id,
        "title": board["title"],
        "kind": board.get("kind", "study"),
        "revision": revision,
        "items": [items[item_id] for item_id in selected],
        "links": links,
        "threads": thread_refs,
        "references": board.get("references", {}),
        "public_origin": _public_origin(board.get("public_origin")),
    }

    reviewers = _ids(payload.get("reviewers"), "Reviewers", count=20)
    owner = _id(payload.get("owner"), "Decision owner")
    if not reviewers or {actor["id"], owner}.intersection(reviewers):
        raise ReviewInvalid("Assign reviewers other than the author and decision owner.")
    custom_checks = _texts(payload.get("checklist", []), "Custom checklist", count=20, limit=240)
    labels = [label.casefold() for _, label in DEFAULT_CHECKS] + [
        label.casefold() for label in custom_checks
    ]
    if len(set(labels)) != len(labels):
        raise ReviewInvalid("Checklist labels must be distinct.")
    checks = [
        {"id": check_id, "label": label}
        for check_id, label in DEFAULT_CHECKS
        + tuple((f"custom-{index}", label) for index, label in enumerate(custom_checks, start=1))
    ]
    review_kind = payload.get("review_kind", "design")
    if review_kind not in ("design", "results"):
        raise ReviewInvalid("Review kind must be design or results.")
    evidence = _texts(payload.get("evidence", []), "Evidence", count=50)
    if review_kind == "results" and not evidence:
        raise ReviewInvalid("A results review requires at least one evidence reference.")
    predecessor = payload.get("predecessor") or None
    if predecessor is not None:
        predecessor = _id(predecessor, "Previous review")
    return {
        "schema": 1,
        "board": pinned,
        "title": _text(payload.get("title"), "Review title", 200),
        "objective": _text(payload.get("objective"), "Objective"),
        "rationale": _text(payload.get("rationale", ""), "Rationale", required=False),
        "owner": owner,
        "author": actor,
        "results": _text(payload.get("results"), "Results or verification plan"),
        "review_kind": review_kind,
        "reviewers": reviewers,
        "checklist": checks,
        "evidence": evidence,
        "predecessor": predecessor,
    }
