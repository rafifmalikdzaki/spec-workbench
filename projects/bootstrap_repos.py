#!/usr/bin/env python3
"""Materialize standalone multi-commit Git repositories for both major spec-workbench projects."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
from pathlib import Path

PROJECTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = PROJECTS_DIR.parent
DEFAULT_TARGET_ROOT = REPO_ROOT.parent / "spec-workbench-demos"

PROJECT_CONFIGS = (
    {
        "slug": "fraud-graph-risk-engine",
        "v1_commit": "Initialize fraud graph risk engine v0.1.0 baseline",
        "v2_commit": "Record motif GNN degree-normalized damping audit and v0.2.0 lock",
        "v2_note": (
            "\n### v0.2.0 Production Gate Audit\n\n"
            "Verified across all 36 entities (`3` fraud rings, `1` retail hub, "
            "`23` clean accounts) that `motif-gnn` achieves `precision_at_12 = 1.0`, "
            "`recall_at_2pct_fpr = 1.0`, `roc_auc = 1.0`, and `hub_fp_ratio = 0.0`.\n"
        ),
        "dispositions": [
            ("modeling", "Recorded v0.2.0 three-architecture ablation production gate audit"),
            ("metrics", "Confirmed precision_at_12=1.0 and recall_at_2pct_fpr=1.0 hold unchanged"),
            ("analysis", "Confirmed retail hub false-positive ratio remains 0.0"),
        ],
    },
    {
        "slug": "clinical-trial-adaptive-dosing",
        "v1_commit": "Initialize clinical trial adaptive dosing v0.1.0 baseline",
        "v2_commit": "Record EWOC isotonic controller safety audit and v0.2.0 lock",
        "v2_note": (
            "\n### v0.2.0 Safety Committee Audit\n\n"
            "Confirmed across 16 sequential cohorts (`48` patients) that `ewoc-isotonic` selects "
            "the true MTD (`D4 = 80mg`, `mtd_correct = 1.0`) with `overdose_rate = 0.0` "
            "(`4` total DLTs vs `33` under `greedy-utility`) and `target_band_rate = 0.875`.\n"
        ),
        "dispositions": [
            ("modeling", "Recorded v0.2.0 Safety Committee three-policy ablation audit"),
            ("metrics", "Confirmed mtd_correct=1.0, overdose_rate=0.0, and target_band_rate=0.875"),
            ("analysis", "Confirmed total_dlts=4 <= 10 and zero D5-D6 allocations"),
        ],
    },
)


def _run(cmd: list[str], cwd: Path) -> str:
    proc = subprocess.run(cmd, cwd=cwd, text=True, capture_output=True, check=True)
    return proc.stdout.strip()


def _spec(dest_dir: Path, *args: str) -> str:
    cmd = ["uv", "run", "--project", str(REPO_ROOT), "spec", "--root", str(dest_dir), *args]
    return _run(cmd, cwd=dest_dir)


def _write_lock(dest_dir: Path) -> None:
    from spec_workbench import design

    tree = design.Tree.open(dest_dir)
    snap = design.snapshot(tree, strict=True)
    design.atomic_write(tree.path(design.LOCK), design.json_bytes(snap))


def _save_all_runs(dest_dir: Path, commit_sha: str) -> list[str]:
    from spec_workbench import evidence

    ev_dir = dest_dir / "reports" / "evidence"
    if ev_dir.exists():
        shutil.rmtree(ev_dir)
    ev_dir.mkdir(parents=True, exist_ok=True)
    rel_paths = []
    for run_file in sorted((dest_dir / "runs").glob("*.json")):
        payload = json.loads(run_file.read_text())
        out_path = evidence.save_run(
            dest_dir,
            "local",
            payload["id"],
            payload["classification"],
            payload["metrics"],
            payload["parameters"],
            {"status": payload["status"], "commit": commit_sha},
        )
        rel_paths.append(out_path.relative_to(dest_dir).as_posix())
    return rel_paths


def materialize_project(config: dict, target_root: Path) -> Path:
    slug = config["slug"]
    src_dir = PROJECTS_DIR / slug
    dest_dir = target_root / slug

    if dest_dir.exists():
        shutil.rmtree(dest_dir)
    target_root.mkdir(parents=True, exist_ok=True)
    shutil.copytree(
        src_dir,
        dest_dir,
        ignore=shutil.ignore_patterns(
            "__pycache__", "*.pyc", ".spec-workbench", "design.lock.json", "design-review.json"
        ),
    )
    ev_dir = dest_dir / "reports" / "evidence"
    if ev_dir.exists():
        shutil.rmtree(ev_dir)

    from spec_workbench import design, evidence, manifest_edit, review

    _run(["git", "init", "-b", "main"], cwd=dest_dir)
    _run(["git", "config", "user.name", "Spec Workbench Maintainer"], cwd=dest_dir)
    _run(["git", "config", "user.email", "maintainer@spec-workbench.local"], cwd=dest_dir)

    # 1. Commit source code so its commit SHA is an ancestor for evidence validation
    _run(["git", "add", "."], cwd=dest_dir)
    _run(
        ["git", "commit", "-m", "Import project skeleton and multi-module implementation"],
        cwd=dest_dir,
    )
    code_sha = _run(["git", "rev-parse", "HEAD"], cwd=dest_dir)

    # 2. Save signed evidence snapshots pointing to code_sha and register them in design.yaml
    ev_paths = _save_all_runs(dest_dir, code_sha)
    working = design.Tree.open(dest_dir)
    old_ev = design.manifest(working)["processes"]["metrics"].get("required_evidence") or []
    manifest_edit.edit_stage(
        working, "metrics", rm_evidence=old_ev, add_evidence=ev_paths, relock=True
    )
    _run(["git", "add", "."], cwd=dest_dir)
    _run(["git", "commit", "-m", config["v1_commit"]], cwd=dest_dir)
    v1_sha = _run(["git", "rev-parse", "HEAD"], cwd=dest_dir)
    design.approve(design.Tree.open(dest_dir), "v0.1.0", v1_sha)

    # Copy signed evidence and lock back to template project directory
    src_ev = src_dir / "reports" / "evidence"
    if src_ev.exists():
        shutil.rmtree(src_ev)
    shutil.copytree(dest_dir / "reports" / "evidence", src_ev)
    shutil.copy2(dest_dir / "design.yaml", src_dir / "design.yaml")
    shutil.copy2(dest_dir / "design.lock.json", src_dir / "design.lock.json")

    # 3. Create v0.2.0 evolution commit on docs/design/modeling.md with dispositions & lock
    modeling_doc = dest_dir / "docs" / "design" / "modeling.md"
    modeling_doc.write_text(modeling_doc.read_text().rstrip() + "\n" + config["v2_note"])
    before = design.Tree.open(dest_dir, "v0.1.0")
    after = design.Tree.open(dest_dir)
    for proc_id, reason in config["dispositions"]:
        review.record_disposition(before, after, proc_id, reason)
    _write_lock(dest_dir)
    _run(["git", "add", "."], cwd=dest_dir)
    _run(["git", "commit", "-m", config["v2_commit"]], cwd=dest_dir)
    v2_sha = _run(["git", "rev-parse", "HEAD"], cwd=dest_dir)
    design.approve(design.Tree.open(dest_dir), "v0.2.0", v2_sha)

    # 4. Run incremental repro, import traces, import boards, and approve review
    _spec(dest_dir, "repro")
    for trace_file in sorted((dest_dir / "traces").glob("*.json")):
        payload = json.loads(trace_file.read_text())
        evidence.save_trace(dest_dir, payload)

    imported_raw = _spec(
        dest_dir,
        "--json",
        "--identity",
        "author",
        "board",
        "import",
        str(dest_dir / "board" / "board-export.json"),
    )
    imported_board = json.loads(imported_raw)
    board_id = imported_board["id"]

    dag_board_raw = _spec(
        dest_dir, "--json", "--identity", "author", "board", "new", "Automated Pipeline DAG"
    )
    dag_board_id = json.loads(dag_board_raw)["id"]
    _spec(dest_dir, "--identity", "author", "board", "populate-dag", dag_board_id)
    _spec(dest_dir, "--identity", "author", "board", "layout", dag_board_id)

    proposal = json.loads((dest_dir / "board" / "review-proposal.json").read_text())
    proposal["expected_revision"] = imported_board["revision"]
    proposal_path = dest_dir / ".spec-workbench" / "review-proposal-runtime.json"
    proposal_path.parent.mkdir(parents=True, exist_ok=True)
    proposal_path.write_text(json.dumps(proposal, indent=2) + "\n")
    rev_raw = _spec(
        dest_dir,
        "--json",
        "--identity",
        proposal["owner"],
        "review",
        "open",
        board_id,
        str(proposal_path),
    )
    rev_obj = json.loads(rev_raw)
    rev_id = rev_obj["id"]
    first_reviewer = proposal["reviewers"][0]
    for chk_id in ("objective", "coherence", "ownership", "verification", "custom-1"):
        _spec(dest_dir, "--identity", first_reviewer, "review", "judge", rev_id, chk_id, "--pass")
    _spec(dest_dir, "--identity", first_reviewer, "review", "approve", rev_id)
    proposal_path.unlink(missing_ok=True)

    return dest_dir


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--target-root",
        type=Path,
        default=DEFAULT_TARGET_ROOT,
        help="Parent directory where standalone Git repositories will be created",
    )
    args = parser.parse_args()
    for cfg in PROJECT_CONFIGS:
        repo_path = materialize_project(cfg, args.target_root.resolve())
        print(f"Materialized standalone repository: {repo_path}")


if __name__ == "__main__":
    main()
