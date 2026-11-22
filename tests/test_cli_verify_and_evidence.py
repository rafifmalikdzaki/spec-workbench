"""Tests for local verification (`spec verify`), `spec stage`, and `spec evidence`."""

import json
import sys

import pytest

from spec_workbench import cli, design, evidence, scaffold


def _init_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    tree = design.Tree(repo)
    tree.git("init", "-b", "main")
    tree.git("config", "user.email", "researcher@example.invalid")
    tree.git("config", "user.name", "Researcher")
    scaffold.init(tree, "owner", "backup")
    src = tree.root / "src"
    src.mkdir()
    (src / "prep.py").write_text("fit = 'train'\n")
    lock = design.snapshot(tree, strict=True)
    design.atomic_write(tree.path(design.LOCK), design.json_bytes(lock))
    tree.git("add", "-A")
    tree.git("commit", "-m", "Baseline")
    base = design.Tree.open(tree.root, "HEAD")
    design.approve(tree, "v0.1.0", base.ref)
    return tree, base


def test_stage_mutates_and_validates_manifest_atomically(tmp_path):
    tree, _base = _init_repo(tmp_path)
    res = cli.dispatch(
        cli.parser().parse_args(
            [
                "--root",
                str(tree.root),
                "stage",
                "preprocessing",
                "--add-code",
                "src/prep.py",
                "--add-check",
                "true",
                "--lock",
            ]
        )
    )
    assert res["locked"] is True
    assert "src/prep.py" in res["record"]["code"]
    assert "true" in res["record"]["checks"]
    assert design.validate_lock(tree)

    before_bytes = tree.read(design.MANIFEST)
    with pytest.raises(design.DesignError):
        cli.dispatch(
            cli.parser().parse_args(
                [
                    "--root",
                    str(tree.root),
                    "stage",
                    "preprocessing",
                    "--add-code",
                    "../escape.py",
                ]
            )
        )
    assert tree.read(design.MANIFEST) == before_bytes

    with pytest.raises(design.DesignError):
        cli.dispatch(
            cli.parser().parse_args(
                [
                    "--root",
                    str(tree.root),
                    "stage",
                    "preprocessing",
                    "--owner",
                    "backup",
                ]
            )
        )
    assert tree.read(design.MANIFEST) == before_bytes

    removed = cli.dispatch(
        cli.parser().parse_args(
            ["--root", str(tree.root), "stage", "preprocessing", "--rm-check", "true"]
        )
    )
    assert removed["record"]["checks"] == []


def test_verify_gate_checks_lock_dispositions_evidence_and_run_checks(tmp_path, monkeypatch):
    tree, base = _init_repo(tmp_path)
    cli.dispatch(
        cli.parser().parse_args(
            [
                "--root",
                str(tree.root),
                "stage",
                "preprocessing",
                "--add-code",
                "src/prep.py",
                "--add-check",
                "true",
                "--lock",
            ]
        )
    )
    tree.git("add", "-A")
    tree.git("commit", "-m", "Map preprocessing")
    head = design.Tree.open(tree.root, "HEAD")
    design.approve(tree, "v0.2.0", head.ref)

    monkeypatch.setattr(sys, "argv", ["spec", "--root", str(tree.root), "verify"])
    assert cli.main() == 0

    (tree.root / "src" / "prep.py").write_text("fit = 'train+val'\n")
    assert cli.main() == 2

    cli.dispatch(cli.parser().parse_args(["--root", str(tree.root), "lock"]))
    monkeypatch.setattr(sys, "argv", ["spec", "--root", str(tree.root), "verify"])
    assert cli.main() == 2

    affected = design.impact(head, tree)["processes"]
    for proc in affected:
        cli.dispatch(
            cli.parser().parse_args(
                ["--root", str(tree.root), "disposition", proc, "Checked after edit"]
            )
        )
    monkeypatch.setattr(sys, "argv", ["spec", "--root", str(tree.root), "verify", "--run-checks"])
    assert cli.main() == 0

    cli.dispatch(
        cli.parser().parse_args(
            [
                "--root",
                str(tree.root),
                "stage",
                "preprocessing",
                "--add-check",
                "false",
                "--lock",
            ]
        )
    )
    monkeypatch.setattr(sys, "argv", ["spec", "--root", str(tree.root), "verify", "--run-checks"])
    assert cli.main() == 2

    ev_path = evidence.save_run(
        tree.root,
        "json",
        "bad-commit-run",
        "measured",
        {"acc": 0.9},
        {},
        {"commit": base.ref, "status": "finished"},
    )
    rel_ev = str(ev_path.relative_to(tree.root))
    cli.dispatch(
        cli.parser().parse_args(
            [
                "--root",
                str(tree.root),
                "stage",
                "preprocessing",
                "--rm-check",
                "false",
                "--add-evidence",
                rel_ev,
                "--lock",
            ]
        )
    )
    monkeypatch.setattr(sys, "argv", ["spec", "--root", str(tree.root), "verify"])
    assert cli.main() == 2


def test_evidence_import_list_show_and_diff(tmp_path):
    tree, base = _init_repo(tmp_path)
    run_file = tmp_path / "run_a.json"
    run_file.write_text(
        json.dumps(
            {
                "id": "baseline-1",
                "status": "finished",
                "commit": base.ref,
                "metrics": {"accuracy": 0.80, "loss": 0.50},
                "parameters": {"lr": 0.01},
            }
        )
    )
    saved_rel = cli.dispatch(
        cli.parser().parse_args(
            [
                "--root",
                str(tree.root),
                "evidence",
                "json",
                str(run_file),
                "--class",
                "synthetic",
            ]
        )
    )
    assert saved_rel.startswith("reports/evidence/json-")

    evidence.save_run(
        tree.root,
        "json",
        "candidate-2",
        "measured",
        {"accuracy": 0.85, "loss": 0.40},
        {"lr": 0.005},
        {"commit": base.ref, "status": "finished"},
    )

    listed = cli.dispatch(cli.parser().parse_args(["--root", str(tree.root), "evidence", "list"]))
    assert {row["id"] for row in listed} == {"baseline-1", "candidate-2"}

    only_measured = cli.dispatch(
        cli.parser().parse_args(
            ["--root", str(tree.root), "evidence", "list", "--class", "measured"]
        )
    )
    assert [row["id"] for row in only_measured] == ["candidate-2"]

    shown = cli.dispatch(
        cli.parser().parse_args(["--root", str(tree.root), "evidence", "show", "baseline-1"])
    )
    by_prefix = cli.dispatch(
        cli.parser().parse_args(["--root", str(tree.root), "evidence", "show", shown["digest"][:8]])
    )
    assert by_prefix["digest"] == shown["digest"]

    diff = cli.dispatch(
        cli.parser().parse_args(
            ["--root", str(tree.root), "evidence", "diff", "baseline-1", "candidate-2"]
        )
    )
    assert diff["classification_changed"] is True
    assert diff["metrics"]["accuracy"]["delta"] == pytest.approx(0.05)
    assert diff["metrics"]["loss"]["delta"] == pytest.approx(-0.10)
    assert diff["parameters"]["lr"] == {"before": 0.01, "after": 0.005}

    exp_table = cli.dispatch(
        cli.parser().parse_args(["--root", str(tree.root), "exp", "show", "--sort-by", "accuracy"])
    )
    assert exp_table["baseline_id"] == "baseline-1"
    assert [r["id"] for r in exp_table["runs"]] == ["candidate-2", "baseline-1"]
    assert exp_table["runs"][0]["metric_deltas"]["accuracy"] == pytest.approx(0.05)


def test_trace_metrics_attributes_list_show_and_diff(tmp_path):
    tree, _base = _init_repo(tmp_path)
    trace_a = {
        "schema": 1,
        "id": "trace-alpha-0001",
        "impact": "imp-1",
        "spans": [
            {
                "id": "root-1",
                "parent": None,
                "kind": "handoff",
                "name": "Export context",
                "status": "ok",
                "started_at": "2026-11-22T09:00:00+00:00",
                "duration_ms": 20,
                "error_type": None,
                "links": ["preprocessing"],
                "metrics": {"tokens_in": 120, "tokens_out": 45},
                "attributes": {"model": "local-verifier", "stage": "preprocessing"},
            },
            {
                "id": "val-1",
                "parent": "root-1",
                "kind": "validation",
                "name": "repro:preprocessing:check-1",
                "status": "ok",
                "started_at": "2026-11-22T09:00:00.005000+00:00",
                "duration_ms": 12,
                "error_type": None,
                "links": [],
            },
        ],
    }
    trace_b = {
        "schema": 1,
        "id": "trace-beta-0002",
        "impact": "imp-2",
        "spans": [
            {
                "id": "root-1",
                "parent": None,
                "kind": "handoff",
                "name": "Export context",
                "status": "ok",
                "started_at": "2026-11-22T09:01:00+00:00",
                "duration_ms": 35,
                "error_type": None,
                "links": ["preprocessing"],
                "metrics": {"tokens_in": 150, "tokens_out": 60},
                "attributes": {"model": "local-verifier", "stage": "preprocessing"},
            },
            {
                "id": "val-1",
                "parent": "root-1",
                "kind": "validation",
                "name": "repro:preprocessing:check-1",
                "status": "error",
                "started_at": "2026-11-22T09:01:00.005000+00:00",
                "duration_ms": 25,
                "error_type": "AssertionError",
                "links": [],
            },
        ],
    }
    evidence.save_trace(tree.root, trace_a)
    evidence.save_trace(tree.root, trace_b)

    listed = cli.dispatch(cli.parser().parse_args(["--root", str(tree.root), "trace", "list"]))
    assert len(listed["traces"]) == 2

    shown = cli.dispatch(
        cli.parser().parse_args(["--root", str(tree.root), "trace", "show", "trace-alpha"])
    )
    assert shown["summary"]["metrics"] == {"tokens_in": 120, "tokens_out": 45}
    assert shown["trace"]["spans"][0]["attributes"]["model"] == "local-verifier"

    diff = cli.dispatch(
        cli.parser().parse_args(
            ["--root", str(tree.root), "trace", "diff", "trace-alpha", "trace-beta"]
        )
    )
    assert diff["duration_delta_ms"] == 15
    assert diff["metrics"]["tokens_in"]["delta"] == 30
    assert any(s["status_changed"] for s in diff["spans"])

    bad_trace = {
        **trace_a,
        "id": "bad-trace",
        "spans": [
            {
                **trace_a["spans"][0],
                "attributes": {"prompt": "raw multi\nline user prompt with $pecial chars!"},
            }
        ],
    }
    with pytest.raises(design.DesignError, match="Trace labels"):
        evidence.clean_trace(bad_trace)
