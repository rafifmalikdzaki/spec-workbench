"""Revision-bound review, proposals, stack differences and handoffs."""

import json
import re
import tomllib
from pathlib import Path

from .design import (
    DISPOSITIONS,
    MANIFEST,
    DesignError,
    Tree,
    artifacts,
    atomic_write,
    diff_result,
    digest,
    evidence_snapshot,
    impact,
    json_bytes,
    manifest,
    matches,
    sha,
    text,
    validate_lock,
    verify_path,
)


def context(before, after):
    report = impact(before, after)
    mapping = report["records"]

    def change(old, new):
        return diff_result(before, after, old, new)

    diffs = {}
    stats = {}
    for name, item in mapping.items():
        if item["change"] != "unchanged":
            diffs[name], stats[name] = change(
                item["before"]["path"] if item["before"] else None,
                item["after"]["path"] if item["after"] else None,
            )
    paths = [path for path in report["paths"] if not path.startswith("reports/evidence/")]
    for path in paths:
        diffs[path], stats[path] = change(path, path)
    if before.read(MANIFEST) != after.read(MANIFEST):
        diffs[MANIFEST], stats[MANIFEST] = change(MANIFEST, MANIFEST)
    return {
        "schema": 1,
        "impact": report,
        "diffs": diffs,
        "stats": stats,
        "design": {
            name: (after.read(mapping[name]["after"]["path"]) or b"").decode()
            for name in sorted(set(report["processes"]) | set(report["diagrams"]))
            if mapping[name]["after"]
        },
    }


def document_diff(before, after, artifact_id):
    report = impact(before, after)
    if artifact_id not in report["records"]:
        raise DesignError(f"Unknown artifact: {artifact_id}")
    item = report["records"][artifact_id]
    if item["change"] == "unchanged":
        return {"diff": "", "stats": {"added": 0, "removed": 0}}
    diff, stats = diff_result(
        before,
        after,
        item["before"]["path"] if item["before"] else None,
        item["after"]["path"] if item["after"] else None,
    )
    return {"diff": diff, "stats": stats}


def save_proposal(before, after, obj):
    current = context(before, after)
    report = current["impact"]
    if not isinstance(obj, dict) or obj.get("schema") != 1 or obj.get("impact") != report["digest"]:
        raise DesignError("Proposal is stale or has an unsupported schema")
    changes = obj.get("findings")
    if not isinstance(changes, list):
        raise DesignError("Proposal requires a findings list")
    allowed = artifacts(manifest(after))
    clean = []
    for row in changes:
        target = row.get("target")
        if target not in allowed or allowed[target]["kind"] == "protocol":
            raise DesignError(f"Unknown or unsupported proposal target: {target}")
        citations = row.get("citations")
        if not isinstance(citations, list) or not citations:
            raise DesignError("Cite at least one changed path and line")
        for item in citations:
            path = verify_path(item["path"])
            if path not in report["paths"] or type(item["line"]) is not int or item["line"] < 1:
                raise DesignError(f"Invalid proposal citation: {item}")
            content = after.read(path) or before.read(path)
            if content is None or item["line"] > len(content.splitlines()):
                raise DesignError(f"Proposal citation is outside the file: {item}")
        replacement = row.get("replacement")
        if replacement is not None:
            text(replacement, "replacement")
        clean.append(
            {
                "target": target,
                "explanation": text(row.get("explanation"), "explanation"),
                "citations": [{"path": item["path"], "line": item["line"]} for item in citations],
                "replacement": replacement,
                "expected": report["records"][target]["after"]["hash"],
                "check": text(row.get("check"), "check"),
            }
        )
    proposal = {"schema": 1, "impact": report["digest"], "findings": clean}
    directory = after.root / ".spec-workbench" / "proposals"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{digest(proposal)}.json"
    atomic_write(path, json_bytes(proposal))
    return path


def proposals(root, fingerprint):
    directory = Path(root) / ".spec-workbench" / "proposals"
    return [
        {**obj, "id": path.stem, "stale": obj["impact"] != fingerprint}
        for path in sorted(directory.glob("*.json"))
        if (obj := json.loads(path.read_bytes()))
    ]


def apply_proposal(before, tree, proposal_id, index):
    if not re.fullmatch(r"[0-9a-f]{64}", proposal_id):
        raise DesignError("Invalid proposal ID")
    path = tree.path(f".spec-workbench/proposals/{proposal_id}.json")
    if not path.exists():
        raise DesignError("Proposal was not found")
    proposal = json.loads(path.read_bytes())
    if proposal["impact"] != impact(before, tree)["digest"]:
        raise DesignError("Proposal is stale. Recompute it before applying edits.")
    if type(index) is not int or not 0 <= index < len(proposal["findings"]):
        raise DesignError("Invalid proposal finding index")
    finding = proposal["findings"][index]
    record = artifacts(manifest(tree))[finding["target"]]
    source = tree.read(record["path"])
    if source is None or sha(source) != finding["expected"] or finding["replacement"] is None:
        raise DesignError("No valid edit applies to this source")
    data = finding["replacement"].encode()
    atomic_write(tree.path(record["path"]), data)
    return {"hash": sha(data)}


def dispositions(tree, report):
    raw = tree.read(DISPOSITIONS)
    if raw is None:
        return {}
    obj = json.loads(raw)
    if obj.get("schema") != 1 or obj.get("impact") != report["digest"]:
        return {}
    items = obj.get("dispositions", {})
    if not isinstance(items, dict):
        raise DesignError("Expected review dispositions keyed by process ID")
    for value in items.values():
        text(value, "review disposition")
    return items


def record_disposition(before, after, key, reason):
    report = impact(before, after)
    allowed = set(report["processes"])
    if report["unmapped"]:
        allowed.add("unmapped")
    if key not in allowed:
        raise DesignError(f"No active impact for {key}")
    items = dispositions(after, report)
    items[key] = text(reason, "review disposition")
    atomic_write(
        after.path(DISPOSITIONS),
        json_bytes(
            {
                "schema": 1,
                "impact": report["digest"],
                "dispositions": items,
            }
        ),
    )
    return items


def validate_evidence(tree, process, record):
    errors = []
    for path in record.get("required_evidence", []):
        try:
            raw = tree.read(path)
            if not raw:
                raise DesignError("missing evidence")
            run = evidence_snapshot(raw)
            commit = run["provenance"]["commit"]
            if not commit or not re.fullmatch(r"(?:[a-f0-9]{40}|[a-f0-9]{64})", commit):
                raise DesignError("missing or invalid source commit")
            source = Tree.open(tree.root, commit)
            tree.git("merge-base", "--is-ancestor", source.ref, tree.ref or "HEAD")
            if run["status"].lower() not in {"finished", "completed", "success"}:
                raise DesignError("run has no completed result")
            for file in sorted(set(tree.files()) | set(source.files())):
                if any(matches(file, rule) for rule in record["code"]):
                    if source.read(file) != tree.read(file):
                        raise DesignError(f"source revision differs at {file}")
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            errors.append(f"{process}: {path}: {exc}")
    return errors


def signoff(before, after, *, author, reviews, authority=None):
    report = impact(before, after)
    old, new = manifest(authority or before), manifest(after)
    result = {"impact": report, "required": {}, "errors": []}
    errors, required = result["errors"], result["required"]
    try:
        validate_lock(after)
    except DesignError as exc:
        errors.append(str(exc))
    notes = dispositions(after, report)
    approving = {}
    for row in sorted(reviews, key=lambda item: (item.get("submitted_at") or "", item["id"])):
        user = row["user"]["login"].lower()
        if row["state"] in {"APPROVED", "CHANGES_REQUESTED", "DISMISSED"}:
            approving[user] = (
                row["state"] == "APPROVED"
                and row["commit_id"] == after.ref
                and row["user"].get("type", "User") == "User"
                and f"Design-impact: {report['digest']}" in (row.get("body") or "").splitlines()
            )
    for name in sorted(report["processes"]):
        owner = old["processes"][name]
        required[name] = (
            owner["backup"] if owner["owner"].lower() == author.lower() else owner["owner"]
        )
        errors.extend(validate_evidence(after, name, new["processes"][name]))
    if report["unmapped"]:
        lead = old["design_lead"]
        required["unmapped"] = old["design_backup"] if lead.lower() == author.lower() else lead
    for name, reviewer in required.items():
        if name not in notes:
            errors.append(f"{name}: record an impact disposition")
        if reviewer.lower() == author.lower() or not approving.get(reviewer.lower()):
            errors.append(f"{name}: waiting for approval from {reviewer} on {after.ref}")
    result["passed"] = not errors
    return result


def stack(tree):
    result = {}
    config = manifest(tree)
    for path in tree.files():
        if not any(matches(path, rule) for rule in config.get("stack", [])):
            continue
        raw = tree.read(path)
        if raw is None:
            continue
        if path.endswith("uv.lock"):
            for row in tomllib.loads(raw.decode()).get("package", []):
                name = row["name"]
                key = f"{path}:{name}"
                result.setdefault(key, []).append(row["version"])
        elif path.endswith("pyproject.toml"):
            project = tomllib.loads(raw.decode()).get("project", {})
            result[f"{path}:python"] = project.get("requires-python")
            for requirement in project.get("dependencies", []):
                name = re.split(r"[<>=!~;\[\s]", requirement, maxsplit=1)[0]
                result[f"{path}:{name}"] = requirement
        elif path.endswith("package-lock.json"):
            for key, row in json.loads(raw).get("packages", {}).items():
                if key:
                    result[f"{path}:{key}"] = row.get("version")
        elif path.endswith("package.json"):
            data = json.loads(raw)
            for scope in ("dependencies", "devDependencies", "peerDependencies"):
                for key, version in data.get(scope, {}).items():
                    result[f"{path}:{scope}:{key}"] = version
        elif path.endswith("bun.lock"):
            result.update(bun_stack(path, raw))
        else:
            result[path] = raw.decode().strip()
    explicit = []
    for entry in config.get("technologies", []):
        name = text(entry["name"], "technology name")
        entry_version = text(entry["version"], f"{name} version")
        explicit.append(
            {
                "name": name,
                "version": entry_version,
                "source": entry["source"],
                "processes": entry["processes"],
            }
        )
        result[f"technology:{name}"] = entry_version
    return {"versions": result, "explicit": explicit}


def bun_stack(path, raw):
    result = {}
    # Bun's text lock uses JSONC and records resolution as the first element.
    reading_packages = False
    for line in raw.decode().splitlines():
        if line.strip() == '"packages": {':
            reading_packages = True
        if reading_packages:
            match = re.match(r'\s*"([^"]+)":\s*\["([^"]+)"', line)
            if match:
                key, resolution = match.groups()
                result[f"{path}:{key}"] = resolution
    return result


def stack_diff(before, after):
    left, right = stack(before)["versions"], stack(after)["versions"]
    return {
        key: {"before": left.get(key), "after": right.get(key)}
        for key in sorted(left.keys() | right.keys())
        if left.get(key) != right.get(key)
    }


def handoff(before, after):
    validate_lock(before)
    validate_lock(after)
    outcome = context(before, after)
    review = outcome["impact"]
    obj = manifest(after)
    return {
        **outcome,
        "dispositions": dispositions(after, review),
        "allowed_paths": sorted(
            {path for name in review["processes"] for path in obj["processes"][name]["code"]}
        ),
    }


def verify_local(before, after, *, run_checks=False, all_evidence=False):
    errors = []
    lock_ok = True
    try:
        validate_lock(after)
    except DesignError as exc:
        lock_ok = False
        errors.append(str(exc))

    report = impact(before, after)
    notes = dispositions(after, report)
    affected = sorted(report["processes"])
    missing_dispositions = [name for name in affected if name not in notes]
    if report["unmapped"] and "unmapped" not in notes:
        missing_dispositions.append("unmapped")
    for key in missing_dispositions:
        errors.append(f"{key}: record an impact disposition")

    obj = manifest(after)
    targets = list(obj["processes"]) if all_evidence else affected
    evidence_errors = []
    for name in targets:
        evidence_errors.extend(validate_evidence(after, name, obj["processes"][name]))
    errors.extend(evidence_errors)

    repro_result = None
    if run_checks and affected:
        from . import repro

        plans = repro.plan(after, targets=affected)
        repro_result = repro.execute(after, plans)
        if not repro_result["passed"]:
            failed = [
                stage["process"] for stage in repro_result["stages"] if stage["status"] == "failed"
            ]
            errors.append(f"Checks failed for: {', '.join(failed)}")

    return {
        "passed": not errors,
        "base": before.ref,
        "head": after.ref,
        "digest": report["digest"],
        "lock_ok": lock_ok,
        "affected": affected,
        "missing_dispositions": missing_dispositions,
        "evidence_errors": evidence_errors,
        "repro": repro_result,
        "errors": errors,
    }
