"""Human-oriented terminal formatting for the spec CLI."""

import os
import sys

from . import config, design

_ANSI = {"bold": "1", "dim": "2", "red": "31", "green": "32", "yellow": "33", "cyan": "36"}


def use_color(args, root=None, *, env=None, is_tty=None):
    env_map = os.environ if env is None else env
    tty = sys.stdout.isatty() if is_tty is None else is_tty
    if getattr(args, "no_color", False) or env_map.get("NO_COLOR"):
        return False
    setting = config.get_value("color", root=root, env=env_map) or "auto"
    if setting == "always":
        return True
    if setting == "never":
        return False
    return bool(tty)


def _paint(text, role, color):
    if not color or role not in _ANSI:
        return text
    return f"\033[{_ANSI[role]}m{text}\033[0m"


def _table(headers, rows):
    if not rows:
        return ""
    widths = [
        max(len(headers[i]), *(len(str(row[i])) for row in rows)) for i in range(len(headers))
    ]
    lines = ["  ".join(headers[i].ljust(widths[i]) for i in range(len(headers))).rstrip()]
    lines.append("  ".join("-" * widths[i] for i in range(len(headers))).rstrip())
    for row in rows:
        lines.append("  ".join(str(row[i]).ljust(widths[i]) for i in range(len(headers))).rstrip())
    return "\n".join(lines)


def _format_lock_status(result, color):
    if result.get("fresh"):
        return _paint("Lock check: fresh (matches design.lock.json)", "green", color)
    lines = [_paint("Lock check: stale", "yellow", color)]
    if result.get("missing"):
        lines.append("  design.lock.json is missing")
    if result.get("manifest_changed"):
        lines.append("  design.yaml changed since last lock")
    for name in result.get("changed_records", []):
        lines.append(f"  record changed: {name}")
    for path in result.get("changed_files", []):
        lines.append(f"  file changed:   {path}")
    lines.append("Run: spec lock")
    return "\n".join(lines)


def _format_status(result, color):
    if result.get("mode") == "lock":
        return _format_lock_status(result, color)
    base_ref = result.get("base_ref") or result.get("base") or "HEAD"
    source = result.get("base_source")
    label = f"{base_ref} ({source})" if source else base_ref
    lines = [
        _paint(f"Base: {label} -> working tree", "bold", color),
        f"Impact: {result['digest']}",
    ]
    if "lock_fresh" in result:
        lock_msg = (
            _paint("fresh", "green", color)
            if result["lock_fresh"]
            else _paint("stale (run: spec lock)", "yellow", color)
        )
        lines.append(f"Lock: {lock_msg}")
    changed = [
        (name, item)
        for name, item in result.get("records", {}).items()
        if item["change"] != "unchanged"
    ]
    if changed:
        lines.append("")
        lines.append(_paint("Changed design records:", "bold", color))
        for name, item in changed:
            after = item.get("after") or item.get("before") or {}
            lines.append(f"  {item['change']:9} {name}  ({after.get('path', '')})")
    dispositions = result.get("dispositions", {})
    processes = result.get("processes", {})
    if processes:
        lines.append("")
        lines.append(_paint("Affected processes:", "bold", color))
        for name, reasons in processes.items():
            tag = (
                _paint("[disposed]", "green", color)
                if name in dispositions
                else _paint("[needs disposition]", "yellow", color)
            )
            lines.append(f"  {name} {tag}: {', '.join(reasons)}")
            checks = result.get("checks", {}).get(name, [])
            if checks:
                lines.append(f"    checks: {', '.join(checks)}")
    unmapped = result.get("unmapped", [])
    if unmapped:
        tag = (
            _paint("[disposed]", "green", color)
            if "unmapped" in dispositions
            else _paint("[needs disposition]", "yellow", color)
        )
        lines.append("")
        lines.append(f"Unmapped {tag}: {', '.join(unmapped)}")
    if not changed and not processes and not unmapped:
        lines.append("")
        lines.append(_paint("Clean: no design impact.", "green", color))
    return "\n".join(lines)


def _format_diff(args, result, color):
    if getattr(args, "stat", False):
        stats = result.get("stats", {})
        if not stats:
            return "No differences."
        width = max(len(path) for path in stats)
        total_add = sum(entry["added"] for entry in stats.values())
        total_rem = sum(entry["removed"] for entry in stats.values())
        max_changes = max(1, *(entry["added"] + entry["removed"] for entry in stats.values()))
        lines = []
        for path, entry in stats.items():
            added, removed = entry["added"], entry["removed"]
            changes = added + removed
            scale = min(20, changes) if max_changes <= 20 else round((changes / max_changes) * 20)
            plus_n = round((added / changes) * scale) if changes else 0
            minus_n = max(0, scale - plus_n)
            bar = _paint("+" * plus_n, "green", color) + _paint("-" * minus_n, "red", color)
            lines.append(f" {path.ljust(width)} | {changes:4} {bar}")
        lines.append(
            f" {len(stats)} files changed, {total_add} insertions(+), {total_rem} deletions(-)"
        )
        return "\n".join(lines)
    diffs = [text.rstrip("\n") for text in result.get("diffs", {}).values() if text]
    return "\n\n".join(diffs) if diffs else "No differences."


def _format_stack(result, color):
    if isinstance(result, dict) and "versions" in result:
        versions = result["versions"]
        if not versions:
            return "No tracked stack dependencies."
        return "\n".join(f"{key}  {value}" for key, value in versions.items())
    if not result:
        return "No dependency changes."
    rows = [
        [key, entry.get("before") or "-", entry.get("after") or "-"]
        for key, entry in result.items()
    ]
    return _table(["PACKAGE", "BEFORE", "AFTER"], rows)


def _format_inventory(result, _color):
    proc_rows = [
        [
            name,
            item["owner"],
            ", ".join(item.get("depends_on", [])) or "-",
            len(item.get("decisions", [])),
            len(item.get("checks", [])),
            len(item.get("code", [])),
        ]
        for name, item in result.get("processes", {}).items()
    ]
    diag_rows = [
        [name, item["kind"], item["path"]] for name, item in result.get("diagrams", {}).items()
    ]
    parts = [
        f"Design lead: {result.get('design_lead')} (backup: {result.get('design_backup')})",
        f"Protocol: {result.get('protocol')}",
        "",
        _table(["PROCESS", "OWNER", "DEPENDS ON", "DECISIONS", "CHECKS", "CODE"], proc_rows),
        "",
        _table(["DIAGRAM", "KIND", "PATH"], diag_rows),
    ]
    return "\n".join(part for part in parts if part is not None)


def _format_show(result, color):
    if "opened" in result:
        return (
            f"{_format_open(result['opened'], color)}\nArtifact: {result['id']} ({result['path']})"
        )
    return str(result["source"]).rstrip("\n")


def _format_open(result, color):
    cmd = " ".join(result["command"])
    disp = "display" if result["display"] else "headless"
    return _paint(f"Opened {result['path']} with {cmd} ({result['mode']}, {disp})", "cyan", color)


def _format_edit(result, color):
    if result.get("changed"):
        return _paint(f"Saved {result['path']} ({result['hash'][:12]})", "green", color)
    return f"No changes to {result['path']} ({result['hash'][:12]})"


def _format_log(result, color):
    sections = []
    checkpoints = result.get("checkpoints", [])
    sections.append(_paint("Checkpoints:", "bold", color))
    if checkpoints:
        sections.append(
            _table(
                ["TAG", "COMMIT", "DATE", "MESSAGE"],
                [[c["tag"], c["commit"], c["date"], c["subject"]] for c in checkpoints],
            )
        )
    else:
        sections.append("  (none)")
    commits = result.get("commits", [])
    sections.append("")
    sections.append(_paint("Recent design commits:", "bold", color))
    if commits:
        sections.append(
            _table(
                ["COMMIT", "DATE", "SUBJECT"],
                [[c["short"], c["date"], c["subject"]] for c in commits],
            )
        )
    else:
        sections.append("  (none)")
    evidence = result.get("evidence", [])
    sections.append("")
    sections.append(_paint("Evidence snapshots:", "bold", color))
    if evidence:
        sections.append(
            _table(
                ["ID", "PROVIDER", "CLASS", "STATUS", "FETCHED AT"],
                [
                    [e["id"], e["provider"], e["classification"], e["status"], e["fetched_at"]]
                    for e in evidence
                ],
            )
        )
    else:
        sections.append("  (none)")
    return "\n".join(sections)


def _format_config(result, _color):
    if "entries" in result:
        entries = result["entries"]
        if not entries:
            return f"No configuration set ({result['path']})."
        return _table(
            ["KEY", "VALUE", "SOURCE"], [[e["key"], e["value"], e["source"]] for e in entries]
        )
    if "removed" in result:
        status = "Removed" if result["removed"] else "Not set"
        return f"{status} {result['key']} ({result['scope']})"
    if "source" in result:
        return result["value"] if result["value"] is not None else ""
    return f"Set {result['key']} = {result['value']} ({result['scope']})"


def _format_doctor(result, color):
    lines = []
    for check in result.get("checks", []):
        status = check["status"]
        role = "green" if status == "pass" else "yellow" if status == "warn" else "red"
        badge = _paint(f"[{status.upper():4}]", role, color)
        lines.append(f"{badge} {check['name']}: {check['detail']}")
    summary = (
        _paint("Doctor: ready", "green", color)
        if result.get("ok")
        else _paint("Doctor: issues detected", "red", color)
    )
    lines.append("")
    lines.append(summary)
    return "\n".join(lines)


def _format_board(args, result, color):
    cmd = getattr(args, "board_command", None)
    if cmd == "list":
        boards = result.get("boards", [])
        if not boards:
            return "No boards found."
        rows = []
        for board in boards:
            review = board.get("review_status") or {}
            rows.append(
                [
                    board["id"],
                    board["kind"],
                    board["title"],
                    board["revision"],
                    review.get("status", "-"),
                ]
            )
        return _table(["ID", "KIND", "TITLE", "REV", "REVIEW"], rows)
    if cmd in {
        "show",
        "new",
        "add",
        "comment",
        "edit",
        "connect",
        "disconnect",
        "rm",
        "reply",
        "resolve",
        "rename",
        "layout",
        "populate-dag",
        "apply",
    }:
        header = (
            f"Board: {result['title']} ({result['id']})"
            f" · kind={result['kind']} · rev={result['revision']}"
        )
        lines = [_paint(header, "bold", color)]
        items = result.get("items", [])
        if items:
            lines.append(
                _table(
                    ["ITEM", "KIND", "TITLE", "POS", "REF"],
                    [
                        [
                            item["id"],
                            item["kind"],
                            item.get("title") or "-",
                            f"({item.get('x', 0)},{item.get('y', 0)})",
                            item.get("ref") or "-",
                        ]
                        for item in items
                    ],
                )
            )
        links = result.get("links", [])
        if links:
            lines.append("")
            lines.append(
                _table(
                    ["LINK", "FROM", "TO", "LABEL"],
                    [[lk["id"], lk["from"], lk["to"], lk.get("label") or "-"] for lk in links],
                )
            )
        threads = result.get("threads", [])
        if threads:
            lines.append("")
            lines.append(
                _table(
                    ["THREAD", "ITEM", "STATE", "COMMENTS"],
                    [
                        [
                            th["id"],
                            th["item_id"],
                            "resolved" if th.get("resolved") else "open",
                            len(th.get("comments", [])),
                        ]
                        for th in threads
                    ],
                )
            )
        return "\n".join(lines)
    if cmd == "history":
        changes = result.get("changes", [])
        if not changes:
            return f"No history changes (rev {result.get('revision', 0)})."
        return _table(
            ["REV", "KIND", "TARGET", "ACTOR", "AT"],
            [
                [c["revision"], c["kind"], c["target"], c["actor"]["id"], c["created_at"]]
                for c in changes
            ],
        )
    if cmd in {"push", "pull"}:
        return (
            f"{cmd.capitalize()}ed board {result['source_id']} -> {result['target_id']} "
            f"({result['title']}, rev {result['revision']})"
        )
    return design.json_bytes(result).decode().rstrip()


def _format_review(args, result, color):
    cmd = getattr(args, "review_command", None)
    if cmd == "list":
        reviews = result.get("reviews", [])
        if not reviews:
            return "No reviews found."
        return _table(
            ["ID", "TITLE", "STATUS", "KIND", "OWNER", "REV", "DIGEST"],
            [
                [
                    r["id"],
                    r["title"],
                    r["status"],
                    r["review_kind"],
                    r["owner"],
                    r["revision"],
                    r["digest"][:12],
                ]
                for r in reviews
            ],
        )
    if cmd in {
        "open",
        "show",
        "apply",
        "judge",
        "block",
        "respond",
        "resolve",
        "comment",
        "approve",
    }:
        snap = result["snapshot"]
        title_line = (
            f"Review: {snap['title']} ({result['id']})"
            f" · {result['status']} · rev={result['revision']}"
        )
        meta_line = (
            f"Owner: {snap['owner']}"
            f" · Reviewers: {', '.join(snap['reviewers'])}"
            f" · Digest: {result['digest'][:12]}"
        )
        lines = [_paint(title_line, "bold", color), meta_line]
        judged = {(j["check_id"], j["actor"]["id"]): j for j in result.get("judgments", [])}
        check_rows = []
        for check in snap.get("checklist", []):
            outcomes = [
                f"{j['actor']['id']}={'pass' if j['passed'] else 'needs work'}"
                for (cid, _), j in sorted(judged.items())
                if cid == check["id"]
            ]
            check_rows.append([check["id"], check["label"], ", ".join(outcomes) or "-"])
        lines.append("")
        lines.append(_table(["CHECK", "LABEL", "JUDGMENTS"], check_rows))
        blockers = result.get("blockers", [])
        if blockers:
            lines.append("")
            lines.append(
                _table(
                    ["BLOCKER", "CHECK", "STATUS", "BODY"],
                    [
                        [
                            b["id"],
                            b["check_id"],
                            "resolved"
                            if b["resolution"]
                            else "responded"
                            if b["response"]
                            else "open",
                            b["body"][:50],
                        ]
                        for b in blockers
                    ],
                )
            )
        return "\n".join(lines)
    return design.json_bytes(result).decode().rstrip()


def _format_dag(result, color):
    lines = [result["rendered"].rstrip("\n")]
    crit = result.get("critical_path") or {}
    if crit.get("path") and result.get("format") == "ascii":
        chain = " -> ".join(crit["path"])
        dur = f" ({crit['total_duration_ms']}ms)" if crit.get("total_duration_ms") else ""
        lines.append("")
        lines.append(_paint(f"Critical path ({crit['hops']} stages{dur}): {chain}", "cyan", color))
    if result.get("exported"):
        exp = result["exported"]
        lines.append("")
        lines.append(_paint(f"Exported {exp['path']} ({exp['hash'][:12]})", "green", color))
    if result.get("opened"):
        lines.append(_format_open(result["opened"], color))
    return "\n".join(lines)


def _format_repro(result, color):
    lines = []
    for stage in result.get("stages", []):
        status = stage["status"]
        role = (
            "green"
            if status == "passed"
            else "red"
            if status == "failed"
            else "cyan"
            if status == "would run"
            else "dim"
        )
        badge = _paint(f"[{status.upper():10}]", role, color)
        duration = (
            f" ({stage['duration_ms']}ms)"
            if status in {"passed", "failed"} and "duration_ms" in stage
            else ""
        )
        lines.append(f"{badge} {stage['process']}  {stage['reason']}{duration}")
        for chk in stage.get("checks", []):
            code = chk.get("returncode")
            if code is None:
                lines.append(f"  check: {chk['cmd']}")
            elif code != 0:
                summary = f" -> {chk['summary']}" if chk.get("summary") else ""
                lines.append(_paint(f"  failed ({code}): {chk['cmd']}{summary}", "red", color))
    if result.get("trace_id"):
        lines.append(f"Trace: {result['trace_id']}")
    return "\n".join(lines) if lines else "No pipeline stages."


def _format_verify(result, color):
    status_line = (
        _paint("Verification passed", "green", color)
        if result["passed"]
        else _paint("Verification failed", "red", color)
    )
    base_label = result.get("base_ref") or result.get("base") or "HEAD"
    if result.get("base_source"):
        base_label = f"{base_label} ({result['base_source']})"
    lock_state = "fresh" if result["lock_ok"] else "stale"
    lines = [
        status_line,
        f"Base: {base_label} · Digest: {result['digest'][:12]} · Lock: {lock_state}",
    ]
    if result.get("affected"):
        lines.append(f"Affected: {', '.join(result['affected'])}")
    if result.get("repro"):
        lines.append("")
        lines.append(_format_repro(result["repro"], color))
    if result.get("errors"):
        lines.append("")
        lines.append(_paint("Errors:", "red", color))
        lines.extend(f"  - {err}" for err in result["errors"])
    return "\n".join(lines)


def _format_stage(result, color):
    record = result["record"]
    msg = f"Updated stage {result['process']}"
    if result.get("locked"):
        msg += " and refreshed design.lock.json"
    lines = [
        _paint(msg, "green", color),
        f"  owner={record['owner']}  backup={record['backup']}",
        f"  depends_on={record.get('depends_on', [])}",
        f"  code={record['code']}  checks={record['checks']}",
    ]
    return "\n".join(lines)


def _format_exp_table(result, color):
    runs = result.get("runs", [])
    if not runs:
        return "No experiment runs found."
    m_cols = result.get("metric_columns", [])
    p_cols = result.get("param_columns", [])
    headers = ["EXPERIMENT", "CLASS", "PROVIDER", "COMMIT", *m_cols, *p_cols]
    rows = []
    for run in runs:
        label = f"{run['id']} *" if run.get("is_baseline") else run["id"]
        m_cells = []
        for col in m_cols:
            val = run["metrics"].get(col)
            delta = (run.get("metric_deltas") or {}).get(col)
            if val is None:
                m_cells.append("-")
            elif isinstance(delta, (int, float)):
                m_cells.append(f"{val} ({delta:+.4g})")
            else:
                m_cells.append(str(val))
        p_cells = [
            str(run["parameters"].get(col)) if run["parameters"].get(col) is not None else "-"
            for col in p_cols
        ]
        rows.append(
            [
                label,
                run["classification"],
                run["provider"],
                (run["commit"] or "-")[:10],
                *m_cells,
                *p_cells,
            ]
        )
    base_id = result.get("baseline_id")
    footer = f"\nBaseline (*): {base_id}" if base_id else ""
    return (
        _paint("Experiment comparison matrix:", "bold", color)
        + "\n"
        + _table(headers, rows)
        + footer
    )


def _format_trace(result, color):
    if isinstance(result, dict) and "traces" in result:
        items = result["traces"]
        if not items:
            return "No traces found."
        rows = [
            [
                t["id"],
                t["impact"][:12],
                t["span_count"],
                f"{t['total_duration_ms']}ms",
                f"{t['validation_passed']}/{t['validation_total']}",
                t["status_counts"].get("error", 0),
                ", ".join(f"{k}={v}" for k, v in sorted((t.get("metrics") or {}).items())) or "-",
            ]
            for t in items
        ]
        return _table(
            ["TRACE ID", "IMPACT", "SPANS", "DURATION", "VALIDATIONS", "ERRORS", "METRICS"], rows
        )
    if isinstance(result, dict) and "trace" in result and "summary" in result:
        tr = result["trace"]
        sm = result["summary"]
        header = (
            f"Trace: {tr['id']} · impact={tr['impact']} · "
            f"spans={sm['span_count']} · total={sm['total_duration_ms']}ms"
        )
        lines = [_paint(header, "bold", color)]
        if sm.get("metrics"):
            lines.append(
                "Aggregated metrics: "
                + ", ".join(f"{k}={v}" for k, v in sorted(sm["metrics"].items()))
            )
        rows = []
        for sp in tr.get("spans", []):
            meta = []
            for mk, mv in sorted((sp.get("metrics") or {}).items()):
                meta.append(f"{mk}={mv}")
            for ak, av in sorted((sp.get("attributes") or {}).items()):
                meta.append(f"{ak}:{av}")
            rows.append(
                [
                    sp["id"],
                    sp["parent"] or "-",
                    sp["kind"],
                    sp["status"],
                    f"{sp['duration_ms']}ms",
                    sp["name"],
                    ", ".join(meta) or "-",
                ]
            )
        lines.append("")
        lines.append(_table(["SPAN", "PARENT", "KIND", "STATUS", "TIME", "NAME", "META"], rows))
        return "\n".join(lines)
    if isinstance(result, dict) and "duration_delta_ms" in result and "spans" in result:
        left, right = result["left"], result["right"]
        delta = result["duration_delta_ms"]
        header = (
            f"Trace diff: {left['id']} ({left['total_duration_ms']}ms)"
            f" -> {right['id']} ({right['total_duration_ms']}ms, {delta:+d}ms)"
        )
        lines = [_paint(header, "bold", color)]
        if result.get("metrics"):
            lines.append("")
            lines.append(
                _table(
                    ["METRIC", "BEFORE", "AFTER", "DELTA"],
                    [
                        [
                            k,
                            v["before"] if v["before"] is not None else "-",
                            v["after"] if v["after"] is not None else "-",
                            f"{v['delta']:+g}" if isinstance(v["delta"], (int, float)) else "-",
                        ]
                        for k, v in result["metrics"].items()
                    ],
                )
            )
        rows = [
            [
                s["change"],
                s["kind"],
                s["name"],
                f"{s['before_ms']}ms" if s["before_ms"] is not None else "-",
                f"{s['after_ms']}ms" if s["after_ms"] is not None else "-",
                f"{s['delta_ms']:+d}ms" if isinstance(s["delta_ms"], int) else "-",
                f"{s['before_status'] or '-'} -> {s['after_status'] or '-'}"
                if s["status_changed"]
                else (s["after_status"] or "-"),
            ]
            for s in result["spans"]
        ]
        lines.append("")
        lines.append(_table(["CHANGE", "KIND", "SPAN", "BEFORE", "AFTER", "DELTA", "STATUS"], rows))
        return "\n".join(lines)
    return design.json_bytes(result).decode().rstrip()


def _format_evidence(args, result, color):
    subcmd = getattr(args, "evidence_command", None) or getattr(args, "exp_command", None)
    if subcmd in {"table", "show", "list"} and isinstance(result, dict) and "runs" in result:
        return _format_exp_table(result, color)
    if subcmd == "list":
        if not result:
            return "No evidence snapshots found."
        rows = [
            [
                r["id"],
                r["provider"],
                r["classification"],
                r["status"],
                (r["commit"] or "-")[:10],
                ", ".join(f"{k}={v}" for k, v in sorted(r["metrics"].items())) or "-",
            ]
            for r in result
        ]
        return _table(["ID", "PROVIDER", "CLASS", "STATUS", "COMMIT", "METRICS"], rows)
    if subcmd == "show":
        provider_line = (
            f"Provider: {result['provider']}"
            f" · Class: {result['classification']}"
            f" · Status: {result['status']}"
        )
        lines = [
            _paint(f"Evidence: {result['id']} ({result['digest'][:12]})", "bold", color),
            provider_line,
            f"File: {result['path']} · Fetched: {result['fetched_at']}",
        ]
        if result["metrics"]:
            lines.append("")
            lines.append(_table(["METRIC", "VALUE"], sorted(result["metrics"].items())))
        if result["parameters"]:
            lines.append("")
            lines.append(_table(["PARAM", "VALUE"], sorted(result["parameters"].items())))
        return "\n".join(lines)
    if subcmd == "diff":
        left, right = result["left"], result["right"]
        diff_header = (
            f"Evidence diff: {left['id']} ({left['digest'][:8]})"
            f" -> {right['id']} ({right['digest'][:8]})"
        )
        lines = [_paint(diff_header, "bold", color)]
        if result["classification_changed"]:
            lines.append(f"Classification: {left['classification']} -> {right['classification']}")
        if result["status_changed"]:
            lines.append(f"Status: {left['status']} -> {right['status']}")
        if result["metrics"]:
            lines.append("")
            lines.append(
                _table(
                    ["METRIC", "BEFORE", "AFTER", "DELTA"],
                    [
                        [
                            k,
                            v["before"],
                            v["after"],
                            f"{v['delta']:+g}" if isinstance(v["delta"], (int, float)) else "-",
                        ]
                        for k, v in result["metrics"].items()
                    ],
                )
            )
        if result["parameters"]:
            lines.append("")
            lines.append(
                _table(
                    ["PARAM", "BEFORE", "AFTER"],
                    [[k, v["before"], v["after"]] for k, v in result["parameters"].items()],
                )
            )
        if result["provenance"]:
            lines.append("")
            lines.append(
                _table(
                    ["PROVENANCE", "BEFORE", "AFTER"],
                    [
                        [k, v["before"] or "-", v["after"] or "-"]
                        for k, v in result["provenance"].items()
                    ],
                )
            )
        if len(lines) == 1:
            lines.append("No differences.")
        return "\n".join(lines)
    return design.json_bytes(result).decode().rstrip()


def _format_store(result, color):
    if result.get("error"):
        lines = [_paint(f"Error: {result['error']}", "red", color)]
        for conflict in result.get("conflicts") or []:
            lines.append(
                "  conflict:"
                f" board={conflict.get('board', '-')}"
                f" item={conflict.get('item', '-')}"
                f" field={conflict.get('field', '-')}"
                f" ours={conflict.get('ours')!r}"
                f" theirs={conflict.get('theirs')!r}"
            )
        return "\n".join(lines)
    if "fast_forward" in result:
        boards = result.get("merged_board_ids") or result.get("board_ids") or []
        head = (result.get("head") or "-")[:12]
        action = "Fast-forwarded" if result.get("fast_forward") else "Merged"
        return _paint(
            f"{action} {result.get('source', '')} · head={head} · boards={len(boards)}",
            "green",
            color,
        )
    if "objects_copied" in result:
        lines = [
            _paint(
                f"Synced {result.get('objects_copied', 0)} objects"
                f" · refs moved={result.get('refs_moved', 0)}"
                f" · refs skipped={result.get('refs_skipped', 0)}",
                "green" if not result.get("conflicts") else "yellow",
                color,
            )
        ]
        for conflict in result.get("conflicts") or []:
            lines.append(
                f"  conflict: ref={conflict.get('ref', '-')}"
                f" destination={conflict.get('destination')}"
                f" source={conflict.get('source')}"
            )
        return "\n".join(lines)
    if "examined" in result:
        verb = "Would delete" if result.get("dry_run") else "Deleted"
        return _paint(
            f"{verb} {len(result.get('deleted') or [])} objects"
            f" · examined={result.get('examined', 0)}"
            f" · referenced={result.get('referenced', 0)}"
            f" · kept_recent={len(result.get('kept_recent') or [])}"
            f" · kept_no_delete={len(result.get('kept_no_delete') or [])}",
            "yellow" if result.get("dry_run") else "green",
            color,
        )
    if "snapshots" in result:
        snapshots = result.get("snapshots") or []
        if not snapshots:
            return "No snapshots."
        return _table(
            ["DIGEST", "BRANCH", "CREATED", "ACTOR", "BOARDS", "MESSAGE"],
            [
                [
                    item["digest"][:12],
                    item.get("branch") or "main",
                    item["created_at"],
                    item["actor"],
                    item["board_count"],
                    item["message"],
                ]
                for item in snapshots
            ],
        )
    if "branches" in result:
        branches = result.get("branches") or []
        if not branches:
            return "No branches."
        return _table(
            ["BRANCH", "HEAD", "SNAPSHOTS", "CURRENT"],
            [
                [
                    item["name"],
                    (item.get("head") or "-")[:12],
                    item.get("snapshot_count", 0),
                    "current" if item.get("is_current") else "-",
                ]
                for item in branches
            ],
        )
    if "scene_digest" in result and "board_id" in result:
        return _paint(
            f"Restored board {result['board_id']} to {result['scene_digest']} "
            f"from snapshot {result.get('snapshot_digest', '')}",
            "green",
            color,
        )
    if "name" in result and "head" in result and "snapshot_count" in result:
        verb = "Switched to" if "previous_branch" in result else "Created branch"
        head = (result.get("head") or "-")[:12]
        return _paint(
            f"{verb} {result['name']} · head={head} · snapshots={result['snapshot_count']}",
            "green",
            color,
        )
    if "board_heads" in result:
        parent = result.get("parent")
        lines = [
            _paint(f"Snapshot: {result['digest']}", "bold", color),
            f"Created: {result['created_at']} · Actor: {result['actor']}",
            f"Message: {result['message']}",
            f"Branch: {result.get('branch') or 'main'} · Parent: {(parent or '-')[:12]}",
            f"Boards: {result['board_count']}",
        ]
        heads = result.get("board_heads") or []
        if heads:
            lines.append("")
            lines.append(
                _table(
                    ["BOARD", "TITLE", "REV", "DIGEST"],
                    [
                        [head["id"], head["title"], head["revision"], head["digest"][:12]]
                        for head in heads
                    ],
                )
            )
        return "\n".join(lines)
    if "digest" in result and "board_count" in result:
        parent = result.get("parent")
        return _paint(
            f"Snapshot {result['digest']} · branch={result.get('branch') or 'main'}"
            f" · parent={(parent or '-')[:12]} · boards={result['board_count']}"
            f" · {result['created_at']}",
            "green",
            color,
        )
    labels = {
        "planned": ("Migration planned", "cyan"),
        "applied": ("Migration applied", "green"),
        "verified": ("Store verified", "green"),
        "failed": ("Store check failed", "red"),
    }
    label, role = labels.get(result.get("status"), ("Store", "bold"))
    lines = [_paint(f"{label}: {result.get('destination', '')}", role, color)]
    counts = result.get("counts") or {}
    if counts:
        lines.append(" · ".join(f"{key}={value}" for key, value in counts.items()))
    failures = result.get("failures") or []
    if failures:
        lines.append(_paint("Failures:", "red", color))
        lines.extend(f"  - {failure}" for failure in failures)
    return "\n".join(lines)


def render(args, result, *, color=False):
    if isinstance(result, str):
        return result
    command = getattr(args, "command", None)
    if command == "status":
        return _format_status(result, color)
    if command == "diff":
        return _format_diff(args, result, color)
    if command == "stack":
        return _format_stack(result, color)
    if command == "inventory":
        return _format_inventory(result, color)
    if command == "show":
        return _format_show(result, color)
    if command == "open":
        return _format_open(result, color)
    if command == "edit":
        return _format_edit(result, color)
    if command == "log":
        return _format_log(result, color)
    if command == "config":
        return _format_config(result, color)
    if command == "doctor":
        return _format_doctor(result, color)
    if command == "store":
        return _format_store(result, color)
    if command == "dag":
        return _format_dag(result, color)
    if command in {"repro", "check"}:
        return _format_repro(result, color)
    if command == "verify":
        return _format_verify(result, color)
    if command == "stage":
        return _format_stage(result, color)
    if command in {"evidence", "exp"}:
        return _format_evidence(args, result, color)
    if command == "trace":
        return _format_trace(result, color)
    if command == "board":
        return _format_board(args, result, color)
    if command == "review":
        return _format_review(args, result, color)
    return design.json_bytes(result).decode().rstrip()
