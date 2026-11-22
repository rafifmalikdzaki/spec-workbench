"""Summary projections and portable JSON/Markdown exports for pinned reviews."""

import re
from urllib.parse import urlencode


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
