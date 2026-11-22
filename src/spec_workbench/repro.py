"""Incremental stage check execution backed by content-addressed fingerprints."""

import json
import subprocess
import time
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from . import config, design, evidence, pipeline


@dataclass(frozen=True)
class StagePlan:
    process: str
    fingerprint: str
    checks: tuple[str, ...]
    stale: bool
    reason: str


def cache_path(tree):
    return Path(tree.root) / ".spec-workbench" / "repro.json"


def load_cache(tree):
    path = cache_path(tree)
    if not path.is_file():
        return {"schema": 1, "stages": {}}
    try:
        data = json.loads(path.read_bytes())
    except (ValueError, OSError):
        return {"schema": 1, "stages": {}}
    if (
        not isinstance(data, dict)
        or data.get("schema") != 1
        or not isinstance(data.get("stages"), dict)
    ):
        return {"schema": 1, "stages": {}}
    return data


def _save_cache(tree, cache):
    path = cache_path(tree)
    path.parent.mkdir(parents=True, exist_ok=True)
    design.atomic_write(path, design.json_bytes(cache))


def plan(tree, targets=None, *, force=False, single_item=False, downstream=False):
    obj = design.manifest(tree)
    processes = obj["processes"]
    order = pipeline.topological_order(
        processes,
        targets=targets or None,
        downstream=downstream,
        single_item=single_item,
    )
    fingerprints = pipeline.stage_fingerprints(tree)
    cached = load_cache(tree).get("stages", {})
    plans = []
    for name in order:
        checks = tuple(processes[name].get("checks", []))
        fp = fingerprints[name]
        entry = cached.get(name)
        if force:
            stale, reason = True, "forced"
        elif not isinstance(entry, dict) or not entry.get("passed"):
            stale, reason = True, "no prior pass"
        elif entry.get("fingerprint") != fp:
            stale, reason = True, "fingerprint changed"
        else:
            stale, reason = False, "up to date"
        plans.append(
            StagePlan(
                process=name,
                fingerprint=fp,
                checks=checks,
                stale=stale,
                reason=reason,
            )
        )
    return plans


def _impact_digest(tree):
    with suppress(design.DesignError):
        base_ref, _ = config.resolve_base(tree)
        base = design.Tree.open(tree.root, base_ref)
        return design.impact(base, tree)["digest"]
    return design.digest(design.snapshot(tree, strict=False))


def _default_runner(cmd, cwd):
    proc = subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True, check=False)
    output = (proc.stderr or proc.stdout or "").strip()
    return proc.returncode, output


def execute(tree, plans, *, keep_going=False, trace=True, runner=None):
    run_cmd = runner or _default_runner
    cache = load_cache(tree)
    stages_cache = cache.setdefault("stages", {})
    need_trace = trace and any(item.stale and item.checks for item in plans)
    run_trace = evidence.Trace(tree.root, _impact_digest(tree)) if need_trace else None

    results = []
    all_passed = True
    for stage in plans:
        if not stage.stale:
            results.append(
                {
                    "process": stage.process,
                    "status": "skipped",
                    "reason": stage.reason,
                    "fingerprint": stage.fingerprint,
                    "duration_ms": 0,
                    "checks": [],
                }
            )
            continue

        stage_start = time.monotonic_ns()
        check_results = []
        stage_ok = True
        for index, cmd in enumerate(stage.checks, start=1):
            started = time.monotonic_ns()
            if run_trace is not None:
                with run_trace.span("validation", f"repro:{stage.process}:check-{index}"):
                    code, output = run_cmd(cmd, tree.root)
            else:
                code, output = run_cmd(cmd, tree.root)
            elapsed_ms = max(1, round((time.monotonic_ns() - started) / 1_000_000))
            tail = output.splitlines()[-1] if output else ""
            check_results.append(
                {
                    "cmd": cmd,
                    "returncode": code,
                    "duration_ms": elapsed_ms,
                    "summary": tail[:240],
                }
            )
            if code != 0:
                stage_ok = False
                break

        stage_ms = (
            max(1, round((time.monotonic_ns() - stage_start) / 1_000_000)) if stage.checks else 0
        )
        if stage_ok:
            stages_cache[stage.process] = {
                "fingerprint": stage.fingerprint,
                "passed": True,
                "ran_at": datetime.now(UTC).isoformat(),
                "duration_ms": stage_ms,
                "checks": list(stage.checks),
            }
            _save_cache(tree, cache)
            results.append(
                {
                    "process": stage.process,
                    "status": "passed",
                    "reason": stage.reason,
                    "fingerprint": stage.fingerprint,
                    "duration_ms": stage_ms,
                    "checks": check_results,
                }
            )
        else:
            all_passed = False
            results.append(
                {
                    "process": stage.process,
                    "status": "failed",
                    "reason": stage.reason,
                    "fingerprint": stage.fingerprint,
                    "duration_ms": stage_ms,
                    "checks": check_results,
                }
            )
            if not keep_going:
                break

    return {
        "passed": all_passed,
        "dry_run": False,
        "trace_id": run_trace.id if run_trace else None,
        "stages": results,
    }
