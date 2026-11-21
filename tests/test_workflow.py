import json
import threading
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
import yaml

from spec_workbench import design, evidence, review, scaffold
from spec_workbench.server import make_server


def commit(tree, message):
    tree.git("add", "-A")
    tree.git("commit", "-m", message)
    return design.Tree.open(tree.root, "HEAD")


def lock(tree):
    contents = design.json_bytes(design.snapshot(tree, strict=True))
    design.atomic_write(tree.path(design.LOCK), contents)
    return contents


@pytest.fixture
def repository(tmp_path):
    tree = design.Tree(tmp_path)
    tree.git("init", "-b", "main")
    tree.git("config", "user.email", "researcher@example.invalid")
    tree.git("config", "user.name", "Researcher")
    scaffold.init(tree, "owner", "backup")
    source = tree.path("src/preprocess.py")
    source.parent.mkdir()
    source.write_text("center = fit(train)\n")
    config = design.manifest(tree)
    config["processes"]["preprocessing"]["code"] = ["src/preprocess.py", "uv.lock"]
    config["processes"]["preprocessing"]["checks"] = ["verify-fit-isolation"]
    tree.path(design.MANIFEST).write_text(yaml.safe_dump(config))
    lock(tree)
    base = commit(tree, "Research baseline")
    design.approve(tree, "v0.1.0", base.ref)
    return tree, base


def test_named_history_and_move(repository, tmp_path):
    tree, base = repository
    assert lock(tree) == base.read(design.LOCK)
    assert design.approve(tree, "v0.1.0", base.ref)["commit"] == base.ref
    config = design.manifest(tree)
    old = tree.path(config["processes"]["input"]["path"])
    moved = old.with_name("cohort.md")
    old.rename(moved)
    config["processes"]["input"]["path"] = str(moved.relative_to(tree.root))
    tree.path(design.MANIFEST).write_text(yaml.safe_dump(config))
    assert design.impact(base, tree)["records"]["input"]["change"] == "moved"
    with pytest.raises(design.DesignError, match="uncommitted"):
        design.approve(tree, "v0.2.0", base.ref)
    lock(tree)
    head = commit(tree, "Move input record")
    assert "Researcher" in design.blame(head, "input")
    design.approve(tree, "v0.2.0", head.ref)
    with pytest.raises(design.DesignError, match="already pins"):
        design.approve(tree, "v0.1.0", head.ref)
    clone_root = tmp_path / "clone"
    tree.git("clone", "--shared", str(tree.root), str(clone_root))
    clone = design.Tree.open(clone_root, "v0.2.0")
    assert design.validate_lock(clone) == design.validate_lock(head)
    assert design.Tree.open(clone_root, "v0.1.0").ref == base.ref
    assert "input" in review.handoff(base, clone)["impact"]["processes"]


def test_fit_scope_drift_links_unchanged_diagram(repository):
    tree, base = repository
    tree.path("src/preprocess.py").write_text("center = fit(train + held_out)\n")
    tree.path("src/unmapped.py").write_text("new = True\n")
    result = design.impact(base, tree)
    assert result["processes"]["preprocessing"] == ["src/preprocess.py"]
    assert "modeling" in result["processes"]
    assert result["checks"]["preprocessing"] == ["verify-fit-isolation"]
    assert "study-activity" in result["diagrams"]
    assert result["records"]["study-activity"]["change"] == "unchanged"
    assert result["unmapped"] == ["src/unmapped.py"]
    assert (
        "+center = fit(train + held_out)"
        in review.context(base, tree)["diffs"]["src/preprocess.py"]
    )


def test_addition_stats_count_only_the_added_file(repository):
    """A file that did not exist before is all additions and no removals."""
    tree, base = repository
    tree.path("src/added.py").write_text("one = 1\ntwo = 2\nthree = 3\n")
    result = review.context(base, tree)
    assert result["stats"]["src/added.py"] == {"added": 3, "removed": 0}
    # A whole-file addition is one hunk from an empty old side, and the diff it
    # counts is the diff the reader sees.
    diff = result["diffs"]["src/added.py"]
    assert "@@ -0,0 +1,3 @@" in diff
    assert [line for line in diff.splitlines() if line.startswith("+")] == [
        "+++ src/added.py",
        "+one = 1",
        "+two = 2",
        "+three = 3",
    ]


def test_removal_stats_count_only_the_removed_file(repository):
    """A deleted file is all removals; its hunk is an empty new side."""
    tree, base = repository
    tree.path("src/preprocess.py").unlink()
    result = review.context(base, tree)
    assert result["stats"]["src/preprocess.py"] == {"added": 0, "removed": 1}
    diff = result["diffs"]["src/preprocess.py"]
    assert "@@ -1 +0,0 @@" in diff
    assert [line for line in diff.splitlines() if line.startswith("-")] == [
        "--- src/preprocess.py",
        "-center = fit(train)",
    ]


def test_modified_file_counts_both_sides_and_skips_hunk_headers(repository):
    """One changed line reports one added and one removed, never the @@ header."""
    tree, base = repository
    tree.path("src/preprocess.py").write_text("center = fit(held_out)\nextra = True\n")
    result = review.context(base, tree)
    diff = result["diffs"]["src/preprocess.py"]
    assert result["stats"]["src/preprocess.py"] == {"added": 2, "removed": 1}
    # The counts agree with the diff text, which carries headers that are not content.
    added = [
        line
        for line in diff.splitlines()
        if line.startswith("+") and line != "+++ src/preprocess.py"
    ]
    removed = [
        line
        for line in diff.splitlines()
        if line.startswith("-") and line != "--- src/preprocess.py"
    ]
    assert added == ["+center = fit(held_out)", "+extra = True"]
    assert removed == ["-center = fit(train)"]


def test_unchanged_file_has_no_stats_entry(repository):
    """Stats mirror diffs exactly: a file absent from diffs is absent from stats."""
    tree, base = repository
    tree.path("src/preprocess.py").write_text("center = fit(train + held_out)\n")
    result = review.context(base, tree)
    assert "docs/design/modeling.md" not in result["diffs"]
    assert "docs/design/modeling.md" not in result["stats"]
    assert set(result["stats"]) == set(result["diffs"])


def test_deleted_artifact_is_reported_and_cannot_be_locked(repository):
    tree, base = repository
    tree.path("docs/design/input.md").unlink()
    assert design.impact(base, tree)["records"]["input"]["change"] == "deleted"
    with pytest.raises(design.DesignError, match="Missing artifact input"):
        lock(tree)


def test_dependency_only_change(repository):
    tree, base = repository
    tree.path("uv.lock").write_text('[[package]]\nname = "fixture"\nversion = "2.0"\n')
    report = design.impact(base, tree)
    assert report["processes"]["preprocessing"] == ["uv.lock"]
    assert review.stack_diff(base, tree)["uv.lock:fixture"] == {"before": None, "after": ["2.0"]}


def test_proposal_becomes_stale_and_cannot_overwrite_source(repository):
    tree, base = repository
    source = tree.path("src/preprocess.py")
    source.write_text("center = fit(train + held_out)\n")
    report = design.impact(base, tree)
    proposal = {
        "schema": 1,
        "impact": report["digest"],
        "findings": [
            {
                "target": "study-activity",
                "explanation": "The fit population changed.",
                "citations": [{"path": "src/preprocess.py", "line": 1}],
                "replacement": "flowchart TD\n  A[Review leakage]\n",
                "check": "verify-fit-isolation",
            }
        ],
    }
    path = review.save_proposal(base, tree, proposal)
    source.write_text("center = fit(train, mode='changed')\n")
    with pytest.raises(design.DesignError, match="stale"):
        review.apply_proposal(base, tree, path.stem, 0)
    source.write_text("center = fit(train + held_out)\n")
    review.apply_proposal(base, tree, path.stem, 0)
    assert "Review leakage" in tree.path("docs/design/study-activity.mmd").read_text()


def test_signoff_is_exact_and_cannot_use_head_reviewer_assignments(repository):
    tree, base = repository
    cfg = design.manifest(tree)
    cfg["processes"]["preprocessing"]["owner"] = "attacker"
    tree.path(design.MANIFEST).write_text(yaml.safe_dump(cfg))
    tree.path("src/preprocess.py").write_text("center = fit(train, mode='changed')\n")
    packet = design.impact(base, tree)
    for key in packet["processes"]:
        review.record_disposition(base, tree, key, "Reviewed the fit and updated its check.")
    lock(tree)
    head = commit(tree, "Propose new fit")
    row = {
        "id": 1,
        "user": {"login": "attacker"},
        "state": "APPROVED",
        "commit_id": head.ref,
        "body": f"Design-impact: {packet['digest']}",
    }
    assert not review.signoff(base, head, author="author", reviews=[row])["passed"]
    row["user"]["login"] = "owner"
    assert review.signoff(base, head, author="author", reviews=[row])["passed"]
    assert not review.signoff(base, head, author="owner", reviews=[row])["passed"]
    assert not review.signoff(base, head, author="author", reviews=[{**row, "body": ""}])["passed"]
    assert not review.signoff(
        base, head, author="author", reviews=[{**row, "commit_id": base.ref}]
    )["passed"]
    assert not review.signoff(
        base,
        head,
        author="author",
        reviews=[
            row,
            {**row, "state": "DISMISSED", "id": 2},
        ],
    )["passed"]


def test_evidence_must_match_implementation_revision(repository):
    tree, base = repository
    path = evidence.save_run(
        tree.root,
        "json",
        "baseline",
        "synthetic",
        {"accuracy": 1},
        {},
        {"commit": base.ref, "status": "finished"},
    )
    run = design.evidence_snapshot(path.read_bytes())
    assert run["provenance"]["data"] is None
    record = {
        "required_evidence": [str(path.relative_to(tree.root))],
        "code": ["src/preprocess.py"],
    }
    head = commit(tree, "Attach evidence")
    assert review.validate_evidence(head, "preprocessing", record) == []
    tree.path("src/preprocess.py").write_text("center = fit(train + held_out)\n")
    head = commit(tree, "Change the fit population")
    assert "source revision differs" in review.validate_evidence(head, "preprocessing", record)[0]


def test_trace_finds_failed_step_and_keeps_payload_out(repository):
    tree, base = repository
    fingerprint = design.impact(base, tree)["digest"]
    trace_id = evidence.start_agent_trace(tree.root, fingerprint)
    evidence.check_agent_trace(tree.root, trace_id, fingerprint)
    evidence.finish_agent_trace(tree.root, trace_id, error="DesignError")
    traces = evidence.traces(tree.root)
    assert len(traces) == 1
    assert traces[0]["spans"][1]["status"] == "unavailable"
    assert traces[0]["spans"][-1]["status"] == "error"
    assert traces[0]["spans"][-1]["parent"] == traces[0]["spans"][-2]["id"]
    trace = evidence.Trace(tree.root, fingerprint)
    with pytest.raises(RuntimeError):
        with trace.span("tool", "Run validation"):
            raise RuntimeError("private payload")
    readback = next(item for item in evidence.traces(tree.root) if item["id"] == trace.id)
    assert "private payload" not in json.dumps(readback)


def test_span_records_sub_millisecond_work_as_a_measurement(repository):
    # A span that finishes in well under a millisecond still did work. Flooring
    # it to 0 ms makes a trace of real spans unreadable, which is what a
    # waterfall draws, so the recorded value rounds instead.
    tree, base = repository
    fingerprint = design.impact(base, tree)["digest"]
    trace = evidence.Trace(tree.root, fingerprint)
    with trace.span("tool", "Instant check"):
        pass
    readback = next(item for item in evidence.traces(tree.root) if item["id"] == trace.id)
    duration = readback["spans"][0]["duration_ms"]
    assert isinstance(duration, int)
    assert duration >= 1


def test_web_api_serves_diff_stats_beside_the_diffs(repository):
    """The reading room reads chips from /api/context, so the route must carry stats."""
    tree, base = repository
    tree.path("src/preprocess.py").write_text("center = fit(held_out)\nextra = True\n")
    with make_server(tree, 0, Path("web/dist")) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        origin = f"http://127.0.0.1:{server.server_port}"
        try:
            response = json.load(urlopen(origin + "/api/context?from=v0.1.0"))
            assert response["stats"]["src/preprocess.py"] == {"added": 2, "removed": 1}
            assert "+center = fit(held_out)" in response["diffs"]["src/preprocess.py"]
        finally:
            server.shutdown()
            worker.join()


def test_web_api_checks_expected_hash_and_origin(repository):
    tree, base = repository
    with make_server(tree, 0, Path("web/dist")) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        origin = f"http://127.0.0.1:{server.server_port}"
        try:
            session = json.load(urlopen(origin + "/api/session"))
            source = json.load(urlopen(origin + "/api/source?id=preprocessing"))
            body = design.json_bytes(
                {
                    "id": "preprocessing",
                    "expected": source["hash"],
                    "source": source["source"] + "\nChanged assumptions.\n",
                }
            )
            headers = {
                "Origin": origin,
                "Content-Type": "application/json",
                "X-Workbench-Token": session["token"],
            }
            with pytest.raises(HTTPError) as error:
                urlopen(Request(origin + "/api/source", data=body))
            assert error.value.code == 403
            json.load(urlopen(Request(origin + "/api/source", data=body, headers=headers)))
            with pytest.raises(HTTPError) as error:
                urlopen(Request(origin + "/api/source", data=body, headers=headers))
            assert error.value.code == 409
            response = json.load(urlopen(origin + "/api/status?from=v0.1.0"))
            assert response["digest"] == design.impact(base, tree)["digest"]
        finally:
            server.shutdown()
            worker.join()


def test_tracker_import_maps_selected_fields_and_keeps_snapshot(repository, monkeypatch):
    import sys
    from types import SimpleNamespace

    tree, base = repository
    config = {"spec.commit": base.ref, "fit": "train", "hidden": "never imported"}
    values = {"accuracy": 0.9, "other": "ignored"}
    run = SimpleNamespace(
        url="https://wandb.ai/team/project/runs/test",
        state="finished",
        commit=None,
        summary=values,
        config=config,
    )
    monkeypatch.setitem(
        sys.modules, "wandb", SimpleNamespace(Api=lambda: SimpleNamespace(run=lambda _: run))
    )
    path = evidence.import_run(
        tree.root,
        "wandb",
        "team/project/test",
        "synthetic",
        metrics=["accuracy"],
        parameters=["fit"],
    )
    values["accuracy"] = 0.8
    persisted = design.evidence_snapshot(path.read_bytes())
    assert persisted["metrics"] == {"accuracy": 0.9}
    assert persisted["parameters"] == {"fit": "train"}
    assert persisted["provenance"]["commit"] == base.ref


def test_existing_research_protocol_survives_init(tmp_path):
    tree = design.Tree(tmp_path)
    tree.git("init", "-b", "main")
    protocol = tmp_path / "docs" / "protocol.md"
    protocol.parent.mkdir()
    protocol.write_text("# Existing protocol\n")
    scaffold.init(tree, "owner", "backup")
    assert protocol.read_text() == "# Existing protocol\n"
    assert design.validate_lock(tree)


def test_signoff_rejects_a_lock_only_change(repository):
    tree, base = repository
    assert review.signoff(base, base, author="author", reviews=[])["passed"]
    tree.path(design.LOCK).write_text("{}\n")
    head = commit(tree, "Change only the lock")
    result = review.signoff(base, head, author="author", reviews=[])
    assert not result["passed"]
    assert result["required"] == {}
    assert "Missing or stale design lock" in result["errors"][0]
