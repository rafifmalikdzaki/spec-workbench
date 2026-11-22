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
