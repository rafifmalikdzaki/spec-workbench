"""Tests for incremental DVC-style stage reproduction (`spec repro`)."""

import json
import sys

import pytest
import yaml

from spec_workbench import cli, design, evidence, pipeline, repro, scaffold


def _init_repo_with_checks(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    tree = design.Tree(repo)
    tree.git("init", "-b", "main")
    tree.git("config", "user.email", "researcher@example.invalid")
    tree.git("config", "user.name", "Researcher")
    scaffold.init(tree, "owner", "backup")

    src_dir = tree.root / "src"
    src_dir.mkdir()
    (src_dir / "input.py").write_text("split = 'group'\n")
    (src_dir / "prep.py").write_text("scale = 1\n")

    cfg = design.manifest(tree)
    cfg["processes"]["input"]["code"] = ["src/input.py"]
    cfg["processes"]["input"]["checks"] = ["echo input-ok >> .repro.log"]
    cfg["processes"]["preprocessing"]["code"] = ["src/prep.py"]
    cfg["processes"]["preprocessing"]["checks"] = ["echo prep-ok >> .repro.log"]
    cfg["processes"]["modeling"]["checks"] = ["echo model-ok >> .repro.log"]
    tree.path(design.MANIFEST).write_text(yaml.safe_dump(cfg, sort_keys=False))

    snap = design.snapshot(tree, strict=True)
    design.atomic_write(tree.path(design.LOCK), design.json_bytes(snap))
    tree.git("add", "-A")
    tree.git("commit", "-m", "Baseline")
    return tree


def test_repro_caches_clean_stages_and_invalidates_downstream(tmp_path):
    tree = _init_repo_with_checks(tmp_path)
    log_file = tree.root / ".repro.log"

    first = cli.dispatch(cli.parser().parse_args(["--root", str(tree.root), "repro", "modeling"]))
    assert first["passed"] is True
    assert first["trace_id"] is not None
    assert [s["process"] for s in first["stages"]] == ["input", "preprocessing", "modeling"]
    assert all(s["status"] == "passed" for s in first["stages"])
    assert log_file.read_text().splitlines() == ["input-ok", "prep-ok", "model-ok"]
    assert len(evidence.traces(tree.root)) == 1

    second = cli.dispatch(cli.parser().parse_args(["--root", str(tree.root), "repro", "modeling"]))
    assert second["passed"] is True
    assert second["trace_id"] is None
    assert all(s["status"] == "skipped" for s in second["stages"])
    assert log_file.read_text().splitlines() == ["input-ok", "prep-ok", "model-ok"]

    (tree.root / "src" / "prep.py").write_text("scale = 2\n")
    third = cli.dispatch(cli.parser().parse_args(["--root", str(tree.root), "repro", "modeling"]))
    statuses = {s["process"]: s["status"] for s in third["stages"]}
    assert statuses == {"input": "skipped", "preprocessing": "passed", "modeling": "passed"}
    assert log_file.read_text().splitlines() == [
        "input-ok",
        "prep-ok",
        "model-ok",
        "prep-ok",
        "model-ok",
    ]


def test_repro_dry_run_force_single_item_and_failure_exit_code(tmp_path, monkeypatch, capsys):
    tree = _init_repo_with_checks(tmp_path)

    dry = cli.dispatch(
        cli.parser().parse_args(["--root", str(tree.root), "repro", "modeling", "--dry-run"])
    )
    assert dry["dry_run"] is True
    assert all(s["status"] == "would run" for s in dry["stages"])
    assert not repro.cache_path(tree).exists()

    single = cli.dispatch(
        cli.parser().parse_args(["--root", str(tree.root), "repro", "modeling", "--single-item"])
    )
    assert [s["process"] for s in single["stages"]] == ["modeling"]

    forced = cli.dispatch(
        cli.parser().parse_args(
            ["--root", str(tree.root), "repro", "modeling", "--single-item", "--force"]
        )
    )
    assert forced["stages"][0]["reason"] == "forced"
    assert forced["stages"][0]["status"] == "passed"

    cfg = design.manifest(tree)
    cfg["processes"]["input"]["checks"] = ["false"]
    tree.path(design.MANIFEST).write_text(yaml.safe_dump(cfg, sort_keys=False))

    monkeypatch.setattr(sys, "argv", ["spec", "--root", str(tree.root), "check", "preprocessing"])
    assert cli.main() == 2
    out = capsys.readouterr().out
    assert "FAIL" in out
    cached = json.loads(repro.cache_path(tree).read_bytes())["stages"]
    assert "preprocessing" not in cached


def test_repro_refuses_cycle(tmp_path):
    tree = _init_repo_with_checks(tmp_path)
    cfg = design.manifest(tree)
    cfg["processes"]["input"]["depends_on"] = ["modeling"]
    tree.path(design.MANIFEST).write_text(yaml.safe_dump(cfg, sort_keys=False))
    with pytest.raises(design.DesignError, match="Cycle detected"):
        pipeline.topological_order(cfg["processes"])


def test_repro_reports_granular_component_drift_reasons(tmp_path):
    tree = _init_repo_with_checks(tmp_path)
    cli.dispatch(cli.parser().parse_args(["--root", str(tree.root), "repro", "modeling"]))

    (tree.root / "src" / "prep.py").write_text("scale = 99\n")
    plans = {p.process: p for p in repro.plan(tree, ["modeling"])}
    assert "code changed (src/prep.py)" in plans["preprocessing"].reason
    assert "upstream changed (preprocessing)" in plans["modeling"].reason

    cli.dispatch(cli.parser().parse_args(["--root", str(tree.root), "repro", "modeling"]))
    doc_path = tree.root / "docs" / "design" / "preprocessing.md"
    doc_path.write_text(doc_path.read_text() + "\nUpdated note.\n")
    plans_after_doc = {p.process: p for p in repro.plan(tree, ["modeling"])}
    assert "doc changed" in plans_after_doc["preprocessing"].reason
    smap = repro.status_map(tree)
    assert smap["input"]["repro_status"] == "passed"
    assert smap["preprocessing"]["repro_status"] == "stale"
