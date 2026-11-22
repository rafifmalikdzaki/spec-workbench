"""Tests for pipeline topology, Mermaid parity, and display auto-opening."""

import sys

import pytest
import yaml

from spec_workbench import cli, design, pipeline, scaffold


def _init_repo(path):
    path.mkdir(parents=True, exist_ok=True)
    tree = design.Tree(path)
    tree.git("init", "-b", "main")
    tree.git("config", "user.email", "researcher@example.invalid")
    tree.git("config", "user.name", "Researcher")
    scaffold.init(tree, "owner", "backup")
    tree.git("add", "-A")
    tree.git("commit", "-m", "Baseline")
    return tree


def test_mermaid_matches_web_pipeline_layout_including_cycles():
    processes = {
        "input": {"depends_on": []},
        "preprocessing": {"depends_on": ["input"]},
        "modeling": {"depends_on": ["preprocessing", "loss"]},
        "loss": {"depends_on": ["modeling"]},
    }
    mermaid = pipeline.render_mermaid(processes)
    assert mermaid.startswith("flowchart TD\n")
    assert '  input["Input"]\n' in mermaid
    assert '  preprocessing["Preprocessing"]\n' in mermaid
    assert "  preprocessing --> input\n" in mermaid
    assert "  modeling -.->|cycle| loss\n" in mermaid
    assert "  loss -.->|cycle| modeling\n" in mermaid

    with pytest.raises(design.DesignError, match="Cycle detected"):
        pipeline.topological_order(processes)

    ascii_text = pipeline.render_ascii(
        processes, status_map={"preprocessing": {"affected": True, "review": True}}
    )
    assert "[review needed]" in ascii_text
    assert "[cycle]" in ascii_text
    dot_text = pipeline.render_dot(processes)
    assert "digraph spec_pipeline {" in dot_text
    assert 'style=dashed, label="cycle"' in dot_text


def test_topological_order_filters_upstream_downstream_and_single():
    processes = {
        "input": {"depends_on": []},
        "preprocessing": {"depends_on": ["input"]},
        "modeling": {"depends_on": ["preprocessing"]},
        "analysis": {"depends_on": ["modeling"]},
    }
    assert pipeline.topological_order(processes) == [
        "input",
        "preprocessing",
        "modeling",
        "analysis",
    ]
    assert pipeline.topological_order(processes, ["modeling"]) == [
        "input",
        "preprocessing",
        "modeling",
    ]
    assert pipeline.topological_order(processes, ["preprocessing"], downstream=True) == [
        "preprocessing",
        "modeling",
        "analysis",
    ]
    assert pipeline.topological_order(processes, ["modeling"], single_item=True) == ["modeling"]


def test_dag_open_uses_preview_without_dirtying_export_unless_requested(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setenv("SPEC_MERMAID_EDITOR", "echo")
    tree = _init_repo(tmp_path / "repo")

    result = cli.dispatch(cli.parser().parse_args(["--root", str(tree.root), "dag", "--open"]))
    assert result["opened"]["launched"] is True
    assert result["opened"]["display"] is True
    assert result["opened"]["command"][0] == "echo"
    assert result["opened"]["path"].endswith("pipeline-preview.mmd")
    assert (tree.root / ".spec-workbench" / "pipeline-preview.mmd").is_file()
    assert not (tree.root / design.PIPELINE).exists()

    exported = cli.dispatch(
        cli.parser().parse_args(["--root", str(tree.root), "open", "pipeline", "--export"])
    )
    assert exported["path"].endswith(design.PIPELINE)
    assert (tree.root / design.PIPELINE).is_file()

    cfg = design.manifest(tree)
    cfg["processes"]["modeling"]["depends_on"] = ["input"]
    tree.path(design.MANIFEST).write_text(yaml.safe_dump(cfg, sort_keys=False))
    monkeypatch.setattr(
        sys, "argv", ["spec", "--root", str(tree.root), "dag", "--format", "mermaid"]
    )
    assert cli.main() == 0


def test_subgraph_slicing_and_critical_path():
    processes = {
        "input": {"depends_on": []},
        "loss": {"depends_on": []},
        "preprocessing": {"depends_on": ["input"]},
        "modeling": {"depends_on": ["preprocessing", "loss"]},
        "metrics": {"depends_on": ["modeling"]},
        "analysis": {"depends_on": ["metrics"]},
    }
    up = pipeline.subgraph(processes, ["modeling"], upstream=True)
    assert list(up.keys()) == ["input", "loss", "preprocessing", "modeling"]
    assert up["modeling"]["depends_on"] == ["preprocessing", "loss"]

    down = pipeline.subgraph(processes, ["modeling"], downstream=True)
    assert list(down.keys()) == ["modeling", "metrics", "analysis"]
    assert down["modeling"]["depends_on"] == []

    aff = pipeline.subgraph(processes, only_affected={"preprocessing", "modeling"})
    assert list(aff.keys()) == ["preprocessing", "modeling"]
    assert aff["modeling"]["depends_on"] == ["preprocessing"]

    crit = pipeline.critical_path(processes)
    assert crit["path"] == ["input", "preprocessing", "modeling", "metrics", "analysis"]
    assert crit["hops"] == 5

    timed = pipeline.critical_path(
        processes,
        {"input": 5, "preprocessing": 10, "loss": 100, "modeling": 20, "metrics": 5, "analysis": 5},
    )
    assert timed["path"] == ["loss", "modeling", "metrics", "analysis"]
    assert timed["total_duration_ms"] == 130
