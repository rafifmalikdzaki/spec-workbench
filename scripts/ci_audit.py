#!/usr/bin/env python3
"""Audit CI run timings for the spec-workbench repository.

Fetches workflow runs via the GitHub API (gh CLI) and breaks each run down
into queue (created -> started), setup (checkout + dependency install steps)
and execution (everything after), at p50 and p95. Usage:

    gh auth status >/dev/null && python3 scripts/ci_audit.py [--runs 150]

Requires the gh CLI authenticated against the repository. Writes a Markdown
report to stdout.
"""

import argparse
import json
import statistics
import subprocess
import sys
from datetime import datetime

REPO = "rafifmalikdzaki/spec-workbench"
WORKFLOW = "test.yml"
SETUP_STEP_HINTS = ("checkout", "setup-", "sync", "install", "cache")


def ts(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


def gh(path):
    out = subprocess.run(
        ["gh", "api", f"repos/{REPO}/actions/{path}", "--paginate", "--jq", "."],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return json.loads(out)


def pct(values, p):
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (p / 100) * (len(ordered) - 1)
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    frac = rank - low
    return ordered[low] * (1 - frac) + ordered[high] * frac


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=150)
    ap.add_argument("--workflow", default=WORKFLOW)
    ap.add_argument("--branch", default=None, help="only include this head branch")
    ap.add_argument("--success-only", action="store_true", help="only successful runs")
    args = ap.parse_args()

    listing = gh(f"workflows/{args.workflow}/runs?per_page=100")
    runs = listing.get("workflow_runs", [])
    if args.branch:
        runs = [r for r in runs if r["head_branch"] == args.branch]
    if args.success_only:
        runs = [r for r in runs if r.get("conclusion") == "success"]
    runs = runs[: args.runs]

    records = []
    for run in runs:
        jobs = gh(f"runs/{run['id']}/jobs?per_page=100").get("jobs", [])
        created, started, finished = (
            ts(run["created_at"]),
            ts(run["run_started_at"]),
            ts(run["updated_at"]),
        )
        queue = (started - created).total_seconds() if started and created else 0.0
        total = (finished - started).total_seconds() if started and finished else 0.0
        setup = exec_time = 0.0
        step_rows = []
        for job in jobs:
            steps = sorted(
                (s for s in job.get("steps", []) if s.get("started_at")),
                key=lambda s: s["started_at"],
            )
            end = ts(job.get("finished_at")) or ts(run["updated_at"])
            for index, step in enumerate(steps):
                ss = ts(step["started_at"])
                sf = ts(steps[index + 1]["started_at"]) if index + 1 < len(steps) else end
                dur = (sf - ss).total_seconds() if ss and sf else 0.0
                step_rows.append((step["name"], dur, step.get("conclusion")))
                name = step["name"].lower()
                if any(h in name for h in SETUP_STEP_HINTS) or name.startswith(
                    ("set up job", "post run", "complete job")
                ):
                    setup += dur
                else:
                    exec_time += dur
        records.append(
            {
                "id": run["id"],
                "branch": run["head_branch"],
                "event": run["event"],
                "conclusion": run.get("conclusion"),
                "queue": queue,
                "total": total,
                "setup": setup,
                "execution": exec_time,
                "steps": step_rows,
            }
        )

    if not records:
        print("No runs found.")
        return 1

    totals = [r["total"] for r in records]
    queues = [r["queue"] for r in records]
    setups = [r["setup"] for r in records]
    execs = [r["execution"] for r in records]

    print(f"# CI audit: {REPO} workflow `{args.workflow}`")
    print(f"\nRuns analyzed: {len(records)} (newest first), generated {datetime.now().isoformat()}")
    print("\n| phase | p50 (s) | p95 (s) |")
    print("| --- | --- | --- |")
    for name, vals in (
        ("queue/waiting", queues),
        ("setup", setups),
        ("execution", execs),
        ("total", totals),
    ):
        print(f"| {name} | {pct(vals, 50):.0f} | {pct(vals, 95):.0f} |")

    print("\n## Slowest steps across runs (median per step name)")
    per_step = {}
    for r in records:
        for name, dur, _concl in r["steps"]:
            per_step.setdefault(name, []).append(dur)
    for name, durs in sorted(per_step.items(), key=lambda kv: -statistics.median(kv[1]))[:12]:
        print(f"- `{name}`: median {statistics.median(durs):.0f}s over {len(durs)} runs")

    print("\n## Runs")
    print("\n| run | branch | event | conclusion | queue s | total s | setup s | exec s |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for r in records:
        print(
            f"| {r['id']} | {r['branch']} | {r['event']} | {r['conclusion']} "
            f"| {r['queue']:.0f} | {r['total']:.0f} | {r['setup']:.0f} | {r['execution']:.0f} |"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
