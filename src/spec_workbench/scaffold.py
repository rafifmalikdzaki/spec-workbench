"""Create a research design in an existing Git repository."""

import re

import yaml

from .design import LOCK, MANIFEST, PROCESSES, DesignError, atomic_write, json_bytes, snapshot

PROMPTS = {
    "input": "Describe versioned input, independent unit, sampling, split, and exclusions.",
    "preprocessing": "Describe transforms, fit population, inference reuse, and leakage checks.",
    "modeling": "Describe the baseline, training, tuning, seeds, and checkpoint selection.",
    "loss": "Describe the objective, weighting, reduction, and rationale.",
    "architecture": "Describe components, interfaces, and why each component is needed.",
    "metrics": "Define units, aggregation, uncertainty, and the success threshold.",
    "analysis": "Describe comparisons, failures, limitations, and supporting run IDs.",
}
DIAGRAM_SOURCES = {
    "study-use-case": (
        "use-case",
        "flowchart LR\n  researcher([Researcher]) --> design[Explain study design]\n",
    ),
    "study-sequence": (
        "sequence",
        "sequenceDiagram\n  Researcher->>Owner: Request review\n"
        "  Owner-->>Researcher: Record decision\n",
    ),
    "study-scenario": (
        "scenario",
        "flowchart TD\n  change[Change proposed] --> check[Verify assumptions]\n",
    ),
    "study-activity": (
        "activity",
        "flowchart LR\n  input[Input] --> preprocessing[Preprocess]\n"
        "  preprocessing --> model[Fit model]\n  model --> metrics[Evaluate]\n",
    ),
}


def init(tree, owner, backup):
    if not all(re.fullmatch(r"[A-Za-z0-9-]{1,39}", value) for value in (owner, backup)):
        raise DesignError("Supply valid GitHub handles for the owner and backup")
    if owner.lower() == backup.lower():
        raise DesignError("The owner and backup must be different")
    config = {
        "schema": 1,
        "design_lead": owner,
        "design_backup": backup,
        "protocol": "docs/protocol.md",
        "watch": ["src/**", "configs/**"],
        "stack": ["pyproject.toml", "uv.lock", "package.json", "package-lock.json"],
        "processes": {},
        "diagrams": {},
    }
    files = {
        config["protocol"]: (
            "# Research protocol\n\nRecord the question, hypothesis, baseline, independent unit, "
            "split, primary metric, and acceptance criterion.\n"
        )
    }
    upstream = None
    for process in PROCESSES:
        path = f"docs/design/{process}.md"
        identifier = f"{process}-design"
        files[path] = (
            f"# {process.capitalize()}\n\n## {identifier}\n\n{PROMPTS[process]}\n\n"
            "Record rationale, alternatives, assumptions, acceptance checks, and evidence.\n"
        )
        config["processes"][process] = {
            "path": path,
            "owner": owner,
            "backup": backup,
            "decisions": [identifier],
            "checks": [],
            "code": [],
            "diagrams": ["study-activity"],
            "depends_on": [upstream] if upstream else [],
        }
        upstream = process
    for identifier, (kind, diagram) in DIAGRAM_SOURCES.items():
        path = f"docs/design/{identifier}.mmd"
        files[path] = diagram
        config["diagrams"][identifier] = {"kind": kind, "path": path}
    config["processes"]["architecture"]["diagrams"].extend(["study-sequence", "study-use-case"])
    config["processes"]["analysis"]["diagrams"].append("study-scenario")
    files[MANIFEST] = yaml.safe_dump(config, sort_keys=False)
    if tree.path(config["protocol"]).is_file():
        del files[config["protocol"]]
    collisions = [name for name in (*files, LOCK) if tree.path(name).exists()]
    if collisions:
        raise DesignError("Scaffold would replace existing files: " + ", ".join(collisions))
    ignore = tree.path(".gitignore")
    existing = ignore.read_bytes() if ignore.exists() else b""
    if b".spec-workbench/" not in existing.splitlines():
        atomic_write(ignore, existing.rstrip(b"\n") + b"\n.spec-workbench/\n")
    for name, source in files.items():
        destination = tree.path(name)
        destination.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(destination, source.encode())
    atomic_write(tree.path(LOCK), json_bytes(snapshot(tree, strict=True)))
    return {"manifest": MANIFEST, "lock": LOCK, "artifacts": sorted(files)}
