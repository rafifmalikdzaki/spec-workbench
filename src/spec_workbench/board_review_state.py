"""State-machine transitions and role guards for pinned design reviews."""

from .board_review_validation import (
    ReviewConflict,
    ReviewForbidden,
    ReviewInvalid,
    ReviewNotFound,
    _id,
    _text,
    _time,
)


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
