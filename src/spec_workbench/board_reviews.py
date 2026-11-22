"""Pinned design reviews, decisions, and portable review records."""

import json
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from uuid import uuid4

from .design import digest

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
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_.@+-]{1,128}", value):
        raise ReviewInvalid(f"{label} is not a valid identifier.")
    return value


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


def _check(state, check_id):
    check_id = _id(check_id, "Checklist item")
    if check_id not in {check["id"] for check in state["snapshot"]["checklist"]}:
        raise ReviewInvalid("Checklist item is not part of the pinned review.")
    return check_id


def _blocker(state, operation):
    identifier = _id(operation.get("blocker_id"), "Blocker")
    for blocker in state["blockers"]:
        if blocker["id"] == identifier:
            return blocker
    raise ReviewNotFound("Unknown review blocker.")


def _checklist_passes(state, reviewer):
    checked = {
        judgment["check_id"]
        for judgment in state["judgments"]
        if judgment["actor"]["id"] == reviewer and judgment["passed"]
    }
    return {check["id"] for check in state["snapshot"]["checklist"]} <= checked


def _comment(state, actor, operation, now):
    item = operation.get("item_id")
    if item is not None:
        item = _id(item, "Comment item")
        if item not in {entry["id"] for entry in state["snapshot"]["board"]["items"]}:
            raise ReviewInvalid("Comment item is not part of the pinned snapshot.")
    body = _text(operation.get("body"), "Comment")
    state["comments"].append(
        {
            "id": operation["op_id"],
            "body": body,
            "item_id": item,
            "actor": actor,
            "at": now,
        }
    )


def _judge(state, actor, operation, now):
    check_id = _check(state, operation.get("check_id"))
    passed = operation.get("passed")
    if type(passed) is not bool:
        raise ReviewInvalid("Checklist judgment must be pass or needs work.")
    reason = _text(operation.get("reason", ""), "Judgment reason", required=not passed)
    state["judgments"] = [
        entry
        for entry in state["judgments"]
        if (entry["check_id"], entry["actor"]["id"]) != (check_id, actor["id"])
    ]
    state["judgments"].append(
        {
            "check_id": check_id,
            "passed": passed,
            "reason": reason,
            "actor": actor,
            "at": now,
        }
    )


def _block(state, actor, operation, now):
    blocker_id = _id(operation.get("blocker_id", operation["op_id"]), "Blocker")
    if any(blocker["id"] == blocker_id for blocker in state["blockers"]):
        raise ReviewConflict("A blocker with this identifier already exists.")
    check_id = _check(state, operation.get("check_id"))
    body = _text(operation.get("body"), "Blocker")
    state["blockers"].append(
        {
            "id": blocker_id,
            "check_id": check_id,
            "body": body,
            "actor": actor,
            "at": now,
            "response": None,
            "resolution": None,
        }
    )


def _respond(state, actor, operation, now):
    blocker = _blocker(state, operation)
    if blocker["resolution"]:
        raise ReviewConflict("This blocker is already resolved.")
    if blocker["response"]:
        raise ReviewConflict(
            "A response is already awaiting review. Add a review comment to clarify."
        )
    body = _text(operation.get("body"), "Owner response")
    blocker["response"] = {"body": body, "actor": actor, "at": now}


def _resolve(state, actor, operation, now):
    blocker = _blocker(state, operation)
    if blocker["resolution"] or not blocker["response"]:
        raise ReviewConflict("An open blocker needs an owner response before resolution.")
    if actor["id"] == blocker["response"]["actor"]["id"]:
        raise ReviewForbidden("A different reviewer must verify the owner's response.")
    body = _text(operation.get("body"), "Verified resolution")
    blocker["resolution"] = {"body": body, "actor": actor, "at": now}


def _approve(state, actor, operation, now):
    if operation.get("digest") != state["digest"]:
        raise ReviewConflict("Approval must refer to the pinned snapshot digest.")
    if any(not blocker["resolution"] for blocker in state["blockers"]):
        raise ReviewConflict("Resolve all blockers before approving this snapshot.")
    if not _checklist_passes(state, actor["id"]):
        raise ReviewConflict("Pass every checklist item before approving this snapshot.")
    if any(approval["actor"]["id"] == actor["id"] for approval in state["approvals"]):
        return False
    state["approvals"].append({"digest": state["digest"], "actor": actor, "at": now})
    state["status"] = "approved"
    return True


_HANDLERS = {
    "comment": _comment,
    "judge": _judge,
    "block": _block,
    "respond": _respond,
    "resolve": _resolve,
    "approve": _approve,
}


def _apply(state, actor, operation):
    kind = operation["kind"]
    snapshot = state["snapshot"]
    if kind in {"judge", "block", "resolve", "approve"}:
        if actor["id"] not in snapshot["reviewers"] or actor["id"] == snapshot["author"]["id"]:
            raise ReviewForbidden("Only an assigned reviewer other than the author may do that.")
    if kind == "respond" and actor["id"] != snapshot["owner"]:
        raise ReviewForbidden("Only the named owner may record a blocker response.")
    if state["status"] == "approved" and kind not in {"comment", "approve"}:
        raise ReviewConflict(
            "This review is approved. Open a revision to change its checklist outcome."
        )
    now = _time()
    changed = _HANDLERS[kind](state, actor, operation, now)
    if changed is not False:
        state["revision"] += 1
        state["events"].append(
            {
                "revision": state["revision"],
                "kind": kind,
                "op_id": operation["op_id"],
                "actor": actor,
                "at": now,
            }
        )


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


def summary(state):
    snapshot = state["snapshot"]
    return {
        "id": state["id"],
        "title": snapshot["title"],
        "status": state["status"],
        "board_id": snapshot["board"]["id"],
        "board_revision": snapshot["board"]["revision"],
        "review_kind": snapshot["review_kind"],
        "owner": snapshot["owner"],
        "revision": state["revision"],
        "digest": state["digest"],
        "created_at": state["created_at"],
    }


def review_items(state):
    return {
        "id": state["id"],
        "title": state["snapshot"]["title"],
        "status": state["status"],
        "item_ids": [item["id"] for item in state["snapshot"]["board"]["items"]],
        "blocked": any(not blocker["resolution"] for blocker in state["blockers"]),
    }


def _public_references(value):
    keys = {
        "available",
        "digest",
        "hash",
        "id",
        "kind",
        "path",
        "ref",
        "revision",
        "status",
        "title",
        "url",
    }

    def descriptor(entry):
        if not isinstance(entry, dict):
            return entry if isinstance(entry, str) else None
        result = {
            key: val for key, val in entry.items() if key in keys and isinstance(val, str | int)
        }
        run = entry.get("run")
        if isinstance(run, dict):
            for key in ("id", "provider", "classification", "status"):
                if isinstance(run.get(key), str):
                    result[f"run_{key}"] = run[key]
        review = entry.get("review")
        if isinstance(review, dict):
            for key in ("id", "digest", "status"):
                if isinstance(review.get(key), str):
                    result[f"review_{key}"] = review[key]
        return result

    if isinstance(value, list):
        return [item for entry in value if (item := descriptor(entry))]
    if isinstance(value, dict):
        return {key: item for key, entry in value.items() if (item := descriptor(entry))}
    return {}


def _board_url(board, **target):
    origin = board.get("public_origin")
    return origin + "/?" + urlencode({"board": board["id"], **target}) if origin else None


def _public_export(state):
    snapshot = state["snapshot"]
    board = snapshot["board"]
    return {
        "schema": 1,
        **summary(state),
        "objective": snapshot["objective"],
        "rationale": snapshot["rationale"],
        "results": snapshot["results"],
        "author": snapshot["author"],
        "evidence": snapshot["evidence"],
        "reviewers": snapshot["reviewers"],
        "predecessor": snapshot["predecessor"],
        "review_url": _board_url(board, review=state["id"]),
        "items": [
            {key: item[key] for key in ("id", "kind", "title", "text", "ref") if key in item}
            for item in board["items"]
        ],
        "links": board["links"],
        "references": _public_references(board["references"]),
        "threads": [
            thread | {"url": url}
            if (url := _board_url(board, item=thread["item_id"], thread=thread["id"]))
            else thread
            for thread in board["threads"]
        ],
        "checklist": [
            {
                **check,
                "judgments": [
                    {key: val for key, val in judgment.items() if key != "reason"}
                    for judgment in state["judgments"]
                    if judgment["check_id"] == check["id"]
                ],
            }
            for check in snapshot["checklist"]
        ],
        "blockers": [
            {
                "id": blocker["id"],
                "check_id": blocker["check_id"],
                "status": "resolved" if blocker["resolution"] else "open",
                "resolution": blocker["resolution"],
            }
            for blocker in state["blockers"]
        ],
        "approvals": state["approvals"],
    }


def _markdown(record):
    def literal(content):
        return re.sub(r"([\\\x60*_<>()\[\]|])", r"\\\1", str(content)).strip()

    label = "Observed results" if record["review_kind"] == "results" else "Verification plan"
    lines = [
        f"# {literal(record['title'])}",
        "",
        f"- Review {record['id']}",
        f"- Snapshot {record['digest']}",
        f"- Board {record['board_id']} · revision {record['board_revision']}",
        f"- Owner {literal(record['owner'])}",
        f"- Status **{record['status']}**",
        "",
        "## Objective",
        "",
        literal(record["objective"]),
        "",
    ]
    if record["review_url"]:
        lines[2] = f"- [Review {record['id']}](<{record['review_url']}>)"
    if record["rationale"]:
        lines.extend(["## Rationale", "", literal(record["rationale"]), ""])
    lines.extend([f"## {label}", "", literal(record["results"]), ""])
    if record["items"]:
        lines.extend(["## Selected ideas", ""])
        for item in record["items"]:
            lines.append(f"- {literal(item.get('title') or item['id'])} · {item['id']}")
            if item.get("text"):
                lines.extend("  > " + line for line in literal(item["text"]).splitlines())
            if item.get("ref"):
                lines.append(f"  Reference {literal(item['ref'])}")
        lines.append("")
    if record["evidence"]:
        lines.extend(
            ["## Evidence", "", *[f"- {literal(entry)}" for entry in record["evidence"]], ""]
        )
    if record["references"]:
        lines.extend(["## Pinned references", ""])
        references = record["references"]
        entries = references.items() if isinstance(references, dict) else enumerate(references, 1)
        for ref, descriptor in entries:
            if isinstance(descriptor, str):
                lines.append(f"- {literal(ref)} · {literal(descriptor)}")
            elif descriptor.get("available") is False:
                lines.append(f"- {literal(ref)} · Unavailable when pinned")
            else:
                details = [
                    f"{key.replace('_', ' ')} {literal(descriptor[key])}"
                    for key in (
                        "path",
                        "hash",
                        "id",
                        "revision",
                        "digest",
                        "review_id",
                        "review_digest",
                        "run_id",
                        "run_classification",
                    )
                    if key in descriptor
                ]
                pieces = [literal(ref), *details]
                lines.append("- " + " · ".join(pieces))
        lines.append("")
    lines.extend(["## Checklist", ""])
    signed = {approval["actor"]["id"] for approval in record["approvals"]}
    for check in record["checklist"]:
        passed = any(
            outcome["passed"] and outcome["actor"]["id"] in signed for outcome in check["judgments"]
        )
        lines.append(f"- [{'x' if passed else ' '}] {literal(check['label'])}")
        for outcome in check["judgments"]:
            result = "pass" if outcome["passed"] else "needs work"
            lines.append(f"  - {literal(outcome['actor']['id'])} · {result}")
    if record["blockers"] or record["threads"]:
        lines.extend(["", "## Discussion", ""])
        for blocker in record["blockers"]:
            lines.append(f"- Blocker {blocker['id']} · {blocker['status']}")
            if blocker["resolution"]:
                lines.extend(
                    "  > " + line for line in literal(blocker["resolution"]["body"]).splitlines()
                )
        for thread in record["threads"]:
            status = "resolved" if thread["resolved"] else "open"
            name = f"Board thread {thread['id']}"
            if thread.get("url"):
                name = f"[{name}](<{thread['url']}>)"
            lines.append(f"- {name} · {status}")
    lines.extend(["", "## Sign-off", ""])
    for approval in record["approvals"]:
        actor = approval["actor"]
        identity = "verified account" if actor["verified"] else "self-attested local identity"
        lines.append(f"- {literal(actor['id'])} · {identity} · {approval['at']}")
    if not record["approvals"]:
        lines.append("Awaiting assigned reviewer sign-off.")
    return "\n".join(lines) + "\n"


class ReviewStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS board_review (
                    id TEXT PRIMARY KEY,
                    board_id TEXT NOT NULL,
                    state TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS board_review_board_id ON board_review(board_id);
                CREATE TABLE IF NOT EXISTS board_review_creation (
                    board_id TEXT NOT NULL,
                    op_id TEXT NOT NULL,
                    fingerprint TEXT NOT NULL,
                    review_id TEXT NOT NULL REFERENCES board_review(id),
                    PRIMARY KEY (board_id, op_id)
                );
                CREATE TABLE IF NOT EXISTS board_review_receipt (
                    review_id TEXT NOT NULL REFERENCES board_review(id),
                    op_id TEXT NOT NULL,
                    fingerprint TEXT NOT NULL,
                    PRIMARY KEY (review_id, op_id)
                );
            """)

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.execute("PRAGMA foreign_keys = ON")
        return db

    @contextmanager
    def _write(self):
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    @staticmethod
    def _get(db, review_id):
        identifier = _id(review_id, "Review")
        row = db.execute("SELECT state FROM board_review WHERE id = ?", (identifier,)).fetchone()
        if row is None:
            raise ReviewNotFound("Design review was not found.")
        return json.loads(row[0])

    def create_review(self, board_snapshot, actor, payload):
        actor = _actor(actor)
        if actor["role"] not in {"editor", "admin"}:
            raise ReviewForbidden("Only editors may open a design review.")
        board_id = _id(_mapping(board_snapshot, "Board").get("id"), "Board")
        payload = _mapping(payload, "Review")
        op_id = payload.get("op_id")
        fingerprint = None
        if op_id is not None:
            op_id = _id(op_id, "Create operation")
            fingerprint = digest({"actor": actor["id"], "payload": payload})
        with self._write() as db:
            if op_id is not None:
                receipt = db.execute(
                    "SELECT fingerprint, review_id FROM board_review_creation "
                    "WHERE board_id = ? AND op_id = ?",
                    (board_id, op_id),
                ).fetchone()
                if receipt:
                    state = self._get(db, receipt[1])
                    if receipt[0] != fingerprint:
                        raise ReviewConflict("Create operation identifier was already used.", state)
                    return state
            snapshot = _pin(board_snapshot, actor, payload)
            if snapshot["predecessor"]:
                previous = self._get(db, snapshot["predecessor"])
                if previous["snapshot"]["board"]["id"] != snapshot["board"]["id"]:
                    raise ReviewInvalid("The previous review must come from the same board.")
            state = {
                "id": uuid4().hex,
                "revision": 0,
                "status": "open",
                "snapshot": snapshot,
                "digest": digest(snapshot),
                "created_at": _time(),
                "comments": [],
                "judgments": [],
                "blockers": [],
                "approvals": [],
                "events": [],
            }
            db.execute(
                "INSERT INTO board_review VALUES (?, ?, ?)",
                (state["id"], board_id, json.dumps(state)),
            )
            if op_id is not None:
                db.execute(
                    "INSERT INTO board_review_creation VALUES (?, ?, ?, ?)",
                    (board_id, op_id, fingerprint, state["id"]),
                )
        return state

    def list_reviews(self, board_id):
        return [summary(state) for state in self.list_states(board_id)]

    def list_states(self, board_id):
        board_id = _id(board_id, "Board")
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT state FROM board_review WHERE board_id = ? ORDER BY rowid DESC",
                (board_id,),
            )
            return [json.loads(row[0]) for row in rows]

    def get_review(self, review_id):
        with closing(self._connect()) as db:
            return self._get(db, review_id)

    def apply(self, review_id, actor, operation):
        actor = _actor(actor)
        operation = _mapping(operation, "Review operation")
        op_id = _id(operation.get("op_id"), "Operation")
        kind = operation.get("kind")
        if not isinstance(kind, str) or kind not in _HANDLERS:
            raise ReviewInvalid("Unknown review operation.")
        fingerprint = digest({"actor": actor["id"], "operation": operation})
        with self._write() as db:
            state = self._get(db, review_id)
            receipt = db.execute(
                "SELECT fingerprint FROM board_review_receipt WHERE review_id = ? AND op_id = ?",
                (review_id, op_id),
            ).fetchone()
            if receipt is not None:
                if receipt[0] != fingerprint:
                    raise ReviewConflict("Operation identifier was already used.", state)
                return state
            try:
                _apply(state, actor, operation)
            except ReviewConflict as error:
                error.current = state
                raise
            db.execute(
                "UPDATE board_review SET state = ? WHERE id = ?", (json.dumps(state), review_id)
            )
            db.execute(
                "INSERT INTO board_review_receipt VALUES (?, ?, ?)", (review_id, op_id, fingerprint)
            )
        return state

    def export(self, review_id, format="json"):
        record = _public_export(self.get_review(review_id))
        if format == "json":
            return record
        if format == "markdown":
            return _markdown(record)
        raise ReviewInvalid("Export format must be json or markdown.")
