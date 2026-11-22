"""Pipeline dependency graph, content-addressed stage fingerprints, and diagram export."""

from collections import deque
from pathlib import Path

from . import design


def title(value):
    words = value.replace("-", " ")
    return words[:1].upper() + words[1:]


def _names(processes):
    ids = list(processes.keys())
    known = set(ids)
    for record in processes.values():
        for dep in record.get("depends_on") or ():
            if dep not in known:
                known.add(dep)
                ids.append(dep)
    return ids


def depths(processes):
    rows = {}
    on_stack = set()

    def visit(identifier):
        if identifier in rows:
            return rows[identifier]
        on_stack.add(identifier)
        depth = 0
        for dep in processes.get(identifier, {}).get("depends_on") or ():
            if dep in on_stack:
                continue
            depth = max(depth, 1 + visit(dep))
        on_stack.remove(identifier)
        rows[identifier] = depth
        return depth

    for identifier in _names(processes):
        visit(identifier)
    return rows


def _reaches(processes, memo, start, target):
    key = (start, target)
    if key in memo:
        return memo[key]
    queue = deque([start])
    seen = set()
    found = False
    while queue and not found:
        current = queue.popleft()
        if current == target:
            found = True
        elif current not in seen:
            seen.add(current)
            queue.extend(processes.get(current, {}).get("depends_on") or ())
    memo[key] = found
    return found


def edges(processes):
    seen = set()
    memo = {}
    result = []
    for source, record in processes.items():
        for dep in record.get("depends_on") or ():
            key = (source, dep)
            if key in seen:
                continue
            seen.add(key)
            result.append(
                {
                    "from": source,
                    "to": dep,
                    "cycle": dep == source or _reaches(processes, memo, dep, source),
                }
            )
    return result


def layout(processes, state_fn=None):
    depth_map = depths(processes)
    rows = {}
    for identifier in processes:
        state = state_fn(identifier) if state_fn else {}
        affected = bool(state.get("affected"))
        review_needed = affected and bool(state.get("review"))
        node = {
            "id": identifier,
            "label": title(identifier),
            "affected": affected,
            "review": review_needed,
        }
        if "repro_status" in state:
            node["repro_status"] = state["repro_status"]
        if "duration_ms" in state:
            node["duration_ms"] = state["duration_ms"]
        if "critical" in state:
            node["critical"] = bool(state["critical"])
        rows.setdefault(depth_map[identifier], []).append(node)
    return {
        "rows": [{"row": row, "nodes": rows[row]} for row in sorted(rows)],
        "edges": edges(processes),
    }


def subgraph(processes, targets=None, *, upstream=False, downstream=False, only_affected=None):
    selected = set(processes.keys())
    if targets:
        unknown = [name for name in targets if name not in processes]
        if unknown:
            raise design.DesignError(f"Unknown process: {', '.join(unknown)}")
        do_up = upstream or not downstream
        do_down = downstream or not upstream
        selected = set(targets)
        if do_up:
            queue = deque(targets)
            while queue:
                current = queue.popleft()
                for dep in processes.get(current, {}).get("depends_on") or ():
                    if dep in processes and dep not in selected:
                        selected.add(dep)
                        queue.append(dep)
        if do_down:
            reverse = {}
            for proc, record in processes.items():
                for dep in record.get("depends_on") or ():
                    reverse.setdefault(dep, []).append(proc)
            queue = deque(targets)
            while queue:
                current = queue.popleft()
                for child in reverse.get(current, ()):
                    if child in processes and child not in selected:
                        selected.add(child)
                        queue.append(child)
    if only_affected is not None:
        affected_set = set(only_affected)
        selected &= affected_set
    filtered = {}
    for name, record in processes.items():
        if name not in selected:
            continue
        deps = [dep for dep in (record.get("depends_on") or ()) if dep in selected]
        filtered[name] = {**record, "depends_on": deps}
    return filtered


def critical_path(processes, durations=None):
    if not processes:
        return {"path": [], "hops": 0, "total_duration_ms": 0}
    dur_map = durations or {}
    use_time = any(dur_map.get(name, 0) > 0 for name in processes)
    memo = {}
    on_stack = set()

    def best(name):
        if name in memo:
            return memo[name]
        on_stack.add(name)
        weight = dur_map.get(name, 0) if use_time else 1
        best_chain = []
        best_score = (-1, -1)
        for dep in processes.get(name, {}).get("depends_on") or ():
            if dep not in processes or dep in on_stack:
                continue
            dep_score, dep_chain = best(dep)
            if dep_score > best_score:
                best_score = dep_score
                best_chain = dep_chain
        on_stack.remove(name)
        chain = [*best_chain, name]
        score = (
            (best_score[0] if best_score[0] >= 0 else 0) + weight,
            len(chain),
        )
        memo[name] = (score, chain)
        return memo[name]

    winner = []
    winner_score = (-1, -1)
    for name in processes:
        score, chain = best(name)
        if score > winner_score:
            winner_score = score
            winner = chain
    total_ms = sum(int(dur_map.get(name, 0)) for name in winner)
    return {"path": winner, "hops": len(winner), "total_duration_ms": total_ms}


def topological_order(processes, targets=None, *, downstream=False, single_item=False):
    if targets:
        unknown = [name for name in targets if name not in processes]
        if unknown:
            raise design.DesignError(f"Unknown process: {', '.join(unknown)}")
        if single_item:
            selected = set(targets)
        elif downstream:
            selected = set(targets)
            reverse = {}
            for proc, record in processes.items():
                for dep in record.get("depends_on") or ():
                    reverse.setdefault(dep, []).append(proc)
            queue = deque(targets)
            while queue:
                current = queue.popleft()
                for child in reverse.get(current, ()):
                    if child not in selected:
                        selected.add(child)
                        queue.append(child)
        else:
            selected = set(targets)
            queue = deque(targets)
            while queue:
                current = queue.popleft()
                for dep in processes.get(current, {}).get("depends_on") or ():
                    if dep in processes and dep not in selected:
                        selected.add(dep)
                        queue.append(dep)
    else:
        selected = set(processes.keys())

    cyclic = sorted(
        {
            edge["from"]
            for edge in edges(processes)
            if edge["cycle"] and edge["from"] in selected and edge["to"] in selected
        }
    )
    if cyclic:
        raise design.DesignError(f"Cycle detected in pipeline dependencies: {', '.join(cyclic)}")

    depth_map = depths(processes)
    order_index = {name: idx for idx, name in enumerate(processes)}
    return sorted(selected, key=lambda name: (depth_map[name], order_index[name]))


def stage_components(tree):
    obj = design.manifest(tree)
    processes = obj["processes"]
    snap = design.snapshot(tree, strict=False)
    records = snap["records"]
    files = snap["files"]

    def local_payload(name):
        record = processes[name]
        patterns = list(record["code"]) + list(record.get("required_evidence", []))
        matched = {
            path: file_hash
            for path, file_hash in sorted(files.items())
            if any(design.matches(path, pat) for pat in patterns)
        }
        return {
            "process": record,
            "doc": records.get(name, {}).get("hash"),
            "diagrams": {
                diag: records.get(diag, {}).get("hash")
                for diag in sorted(record.get("diagrams", []))
            },
            "files": matched,
        }

    locals_by_stage = {name: local_payload(name) for name in processes}
    fingerprints = {}
    upstreams_by_stage = {}
    on_stack = set()

    def fingerprint_of(name):
        if name in fingerprints:
            return fingerprints[name]
        on_stack.add(name)
        deps = sorted(processes.get(name, {}).get("depends_on") or ())
        upstream = {}
        for dep in deps:
            if dep in on_stack or dep not in processes:
                upstream[dep] = locals_by_stage.get(dep)
            else:
                upstream[dep] = fingerprint_of(dep)
        on_stack.remove(name)
        upstreams_by_stage[name] = upstream
        value = design.digest({"local": locals_by_stage[name], "upstream": upstream})
        fingerprints[name] = value
        return value

    for name in processes:
        fingerprint_of(name)

    details = {}
    for name, loc in locals_by_stage.items():
        details[name] = {
            "fingerprint": fingerprints[name],
            "doc": loc["doc"],
            "diagrams": design.digest(loc["diagrams"]),
            "files": loc["files"],
            "upstream": {
                dep: val if isinstance(val, str) else design.digest(val)
                for dep, val in upstreams_by_stage[name].items()
            },
        }
    return details


def stage_fingerprints(tree):
    return {name: item["fingerprint"] for name, item in stage_components(tree).items()}


def render_mermaid(processes):
    graph = layout(processes)
    lines = ["flowchart TD"]
    for row in graph["rows"]:
        for node in row["nodes"]:
            lines.append(f'  {node["id"]}["{node["label"]}"]')
    solid = [edge for edge in graph["edges"] if not edge["cycle"]]
    cycles = [edge for edge in graph["edges"] if edge["cycle"]]
    for edge in solid:
        lines.append(f"  {edge['from']} --> {edge['to']}")
    for edge in cycles:
        lines.append(f"  {edge['from']} -.->|cycle| {edge['to']}")
    return "\n".join(lines) + "\n"


def render_ascii(processes, status_map=None):
    def state_fn(identifier):
        return (status_map or {}).get(identifier, {})

    graph = layout(processes, state_fn)
    cycle_sources = {edge["from"] for edge in graph["edges"] if edge["cycle"]}
    lines = []
    for row_item in graph["rows"]:
        lines.append(f"Row {row_item['row']}:")
        for node in row_item["nodes"]:
            deps = processes.get(node["id"], {}).get("depends_on") or []
            tags = []
            if node["review"]:
                tags.append("review needed")
            elif node["affected"]:
                tags.append("affected")
            if node.get("repro_status") in {"passed", "failed"}:
                tags.append(f"repro:{node['repro_status']}")
            if node.get("critical"):
                tags.append("critical-path")
            if node["id"] in cycle_sources:
                tags.append("cycle")
            tag_text = f" [{', '.join(tags)}]" if tags else ""
            dep_text = f"  <- {', '.join(deps)}" if deps else ""
            lines.append(f"  [{node['id']}] {node['label']}{tag_text}{dep_text}")
    return "\n".join(lines)


def render_dot(processes):
    graph = layout(processes)
    lines = ["digraph spec_pipeline {", "  rankdir=TB;"]
    for row in graph["rows"]:
        for node in row["nodes"]:
            lines.append(f'  "{node["id"]}" [label="{node["label"]}"];')
    for edge in graph["edges"]:
        style = ' [style=dashed, label="cycle"]' if edge["cycle"] else ""
        lines.append(f'  "{edge["from"]}" -> "{edge["to"]}"{style};')
    lines.append("}")
    return "\n".join(lines) + "\n"


def export_pipeline(tree, *, expected=None, force=False):
    text = render_mermaid(design.manifest(tree)["processes"])
    data = text.encode()
    if len(data) > design.PIPELINE_LIMIT:
        raise design.DesignError("The export exceeds the size limit")
    current = tree.read(design.PIPELINE)
    current_hash = design.sha(current) if current is not None else None
    if expected is not None and not force and current_hash != expected:
        raise design.DesignError("The pipeline file changed since last read")
    target = tree.path(design.PIPELINE)
    target.parent.mkdir(parents=True, exist_ok=True)
    design.atomic_write(target, data)
    return {
        "path": design.PIPELINE,
        "full_path": str(target),
        "hash": design.sha(data),
        "changed": current != data,
    }


def write_preview(tree):
    text = render_mermaid(design.manifest(tree)["processes"])
    preview = Path(tree.root) / ".spec-workbench" / "pipeline-preview.mmd"
    preview.parent.mkdir(parents=True, exist_ok=True)
    design.atomic_write(preview, text.encode())
    return preview
