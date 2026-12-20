"""Read and compare design records from working trees and pinned Git trees."""

import difflib
import hashlib
import json
import re
import subprocess
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile

import yaml

from .public_urls import public_url

MANIFEST = "design.yaml"
LOCK = "design.lock.json"
# The pipeline export is the one file the reading room writes: a fixed path
# outside the manifest, so the route that writes it is named here.
PIPELINE = "docs/design/pipeline.mmd"
PIPELINE_LIMIT = 100_000
DISPOSITIONS = "design-review.json"
PROCESSES = ("input", "preprocessing", "modeling", "loss", "architecture", "metrics", "analysis")
DIAGRAMS = {"use-case", "sequence", "scenario", "activity"}
VERSION = re.compile(r"v(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\Z", re.ASCII)
IDENTIFIER = re.compile(r"[a-z][a-z0-9-]*\Z", re.ASCII)


class DesignError(ValueError):
    pass


def json_bytes(value):
    return (json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(value):
    return sha(json_bytes(value))


def atomic_write(path, data):
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(data)
    try:
        if path.exists():
            temporary.chmod(path.stat().st_mode & 0o777)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def verify_path(value):
    if not isinstance(value, str) or not value or "\\" in value or ":" in value:
        raise DesignError(f"Invalid repository path: {value!r}")
    path = PurePosixPath(value)
    if (
        path.as_posix() != value
        or path.is_absolute()
        or any(part in {"..", ".git"} for part in path.parts)
        or not path.parts
    ):
        raise DesignError(f"Invalid repository path: {value!r}")
    return value


def read_yaml(data):
    class UniqueLoader(yaml.SafeLoader):
        def construct_mapping(self, node, deep=False):
            result = super().construct_mapping(node, deep=deep)
            if len(result) != len(node.value):
                raise DesignError("Duplicate YAML key or unsupported merge key")
            return result

    try:
        return yaml.load(data, Loader=UniqueLoader)
    except (yaml.YAMLError, TypeError) as exc:
        raise DesignError(f"Invalid YAML: {exc}") from exc


_READ_SCOPE: ContextVar[dict | None] = ContextVar("workbench_read_scope", default=None)


@contextmanager
def read_scope():
    """Reuse identical repository reads for one read-only operation."""
    token = _READ_SCOPE.set({})
    try:
        yield
    finally:
        _READ_SCOPE.reset(token)


@dataclass(frozen=True)
class Tree:
    root: Path
    ref: str | None = None

    def git(self, *args):
        process = subprocess.run(
            ["git", "-C", str(self.root), *args], capture_output=True, check=False
        )
        if process.returncode:
            raise DesignError(process.stderr.decode(errors="replace").strip() or "Git failed")
        return process.stdout

    @classmethod
    def open(cls, root, ref=None):
        repo = cls(Path(root).resolve())
        top = Path(repo.git("rev-parse", "--show-toplevel").decode().strip())
        if ref and VERSION.fullmatch(ref):
            ref = f"refs/tags/spec/{ref}"
        commit = (
            repo.git("rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}")
            .decode()
            .strip()
            if ref
            else None
        )
        return cls(top, commit)

    def files(self):
        if self.ref:
            data = self.git("ls-tree", "-r", "-z", "--name-only", self.ref)
        else:
            data = self.git("ls-files", "-z", "--cached", "--others", "--exclude-standard")
        return sorted(set(filter(None, data.decode().split("\0"))))

    def path(self, name):
        path = self.root / verify_path(name)
        if path.resolve() != path:
            raise DesignError(f"Symlink paths are unsupported: {name}")
        return path

    def _git_input(self, *args, input_data=b""):
        process = subprocess.run(
            ["git", "-C", str(self.root), *args],
            input=input_data,
            capture_output=True,
            check=False,
        )
        if process.returncode:
            raise DesignError(process.stderr.decode(errors="replace").strip() or "Git failed")
        return process.stdout

    def _read_pinned_many(self, names):
        found = self.git(
            "ls-tree", "-r", "-z", self.ref, "--", *(f":(literal){name}" for name in names)
        )
        requested = set(names)
        blobs = {}
        for row in found.split(b"\0"):
            if not row:
                continue
            header, separator, path_bytes = row.partition(b"\t")
            if not separator:
                continue
            path = path_bytes.decode()
            if path not in requested:
                continue
            mode, kind, oid = header.decode().split(" ", 2)
            if mode not in {"100644", "100755"} or kind != "blob":
                raise DesignError(f"Expected a regular file: {path}")
            blobs[path] = oid
        values = {name: None for name in names}
        if not blobs:
            return values
        oids = list(dict.fromkeys(blobs.values()))
        check = self._git_input(
            "cat-file", "--batch-check", input_data="".join(f"{oid}\n" for oid in oids).encode()
        ).decode()
        for line in check.splitlines():
            parts = line.split(" ")
            if len(parts) != 3 or parts[1] != "blob":
                raise DesignError(f"Expected a regular file object: {line}")
            if int(parts[2]) > 10_000_000:
                raise DesignError("File exceeds the review size limit")
        batch = self._git_input(
            "cat-file", "--batch", input_data="".join(f"{oid}\n" for oid in oids).encode()
        )
        contents = {}
        position = 0
        for _oid in oids:
            newline = batch.find(b"\n", position)
            if newline < 0:
                raise DesignError("Invalid git cat-file batch response")
            header = batch[position:newline].decode().split(" ")
            if len(header) != 3 or header[1] != "blob":
                raise DesignError("Invalid git cat-file batch header")
            size = int(header[2])
            start = newline + 1
            end = start + size
            if batch[end : end + 1] != b"\n":
                raise DesignError("Invalid git cat-file batch payload")
            contents[header[0]] = batch[start:end]
            position = end + 1
        for path, oid in blobs.items():
            values[path] = contents.get(oid)
        return values

    def read_many(self, names):
        unique = list(dict.fromkeys(names))
        for name in unique:
            verify_path(name)
        if not unique:
            return {}
        cache = _READ_SCOPE.get()
        values = {}
        missing = []
        for name in unique:
            key = (str(self.root), self.ref, name)
            if cache is not None and key in cache:
                values[name] = cache[key]
            else:
                missing.append(name)
        if missing:
            if self.ref:
                values.update(self._read_pinned_many(missing))
            else:
                for name in missing:
                    path = self.path(name)
                    if not path.exists():
                        values[name] = None
                    elif not path.is_file() or path.stat().st_size > 10_000_000:
                        raise DesignError(
                            f"Expected a regular file under the review size limit: {name}"
                        )
                    else:
                        values[name] = path.read_bytes()
            if cache is not None:
                for name in missing:
                    cache[(str(self.root), self.ref, name)] = values[name]
        return values

    def read(self, name):
        return self.read_many([name])[name]


def matches(path, pattern):
    return path.startswith(pattern[:-3] + "/") if pattern.endswith("/**") else path == pattern


def require_record(value, fields, label):
    if not isinstance(value, dict) or any(key not in value for key in fields):
        raise DesignError(f"{label} requires {', '.join(fields)}")
    return value


def strings(value, label):
    if not isinstance(value, list) or any(not isinstance(item, str) or not item for item in value):
        raise DesignError(f"{label} must be a list of nonempty strings")
    return value


def text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise DesignError(f"{label} must be nonempty text")
    return value


def valid_patterns(values):
    for pattern in strings(values, "paths"):
        verify_path(pattern[:-3] if pattern.endswith("/**") else pattern)
        if any(char in pattern.removesuffix("/**") for char in "*?["):
            raise DesignError(f"Use an exact path or directory/**: {pattern}")


def manifest(tree):
    raw = tree.read(MANIFEST)
    if raw is None:
        raise DesignError(f"Missing {MANIFEST}")
    obj = require_record(
        read_yaml(raw), ("schema", "design_lead", "protocol", "processes", "diagrams"), MANIFEST
    )
    if obj["schema"] != 1 or not isinstance(obj["processes"], dict):
        raise DesignError("Expected schema 1 and a process mapping")
    if set(obj["processes"]) != set(PROCESSES):
        raise DesignError("Declare all seven process sections")
    text(obj["design_lead"], "design_lead")
    text(obj.get("design_backup"), "design_backup")
    if obj["design_lead"].lower() == obj["design_backup"].lower():
        raise DesignError("The design lead requires a distinct backup")
    verify_path(obj["protocol"])
    valid_patterns(obj.get("watch", []))
    if not isinstance(obj["diagrams"], dict):
        raise DesignError("diagrams must be keyed by ID")
    records = artifacts(obj)
    decisions, diagram_kinds = set(), set()
    paths = [record["path"] for record in records.values()]
    if len(paths) != len(set(paths)):
        raise DesignError("Artifact paths must be unique")
    if len(records) != 1 + len(PROCESSES) + len(obj["diagrams"]):
        raise DesignError("Diagram IDs cannot overlap process IDs or protocol")
    for name, record in obj["processes"].items():
        require_record(record, ("owner", "backup", "decisions", "checks", "code", "diagrams"), name)
        text(record["owner"], f"{name}.owner")
        text(record["backup"], f"{name}.backup")
        if record["owner"].lower() == record["backup"].lower():
            raise DesignError(f"{name} requires a distinct backup")
        valid_patterns(record["code"])
        if set(strings(record["diagrams"], f"{name}.diagrams")) - set(obj["diagrams"]):
            raise DesignError(f"{name} references an unknown diagram")
        if set(strings(record.get("depends_on", []), f"{name}.depends_on")) - set(PROCESSES):
            raise DesignError(f"{name} references an unknown process")
        for key in strings(record["decisions"], f"{name}.decisions"):
            if not IDENTIFIER.fullmatch(key) or key in decisions:
                raise DesignError(f"Decision ID is invalid or reused: {key}")
            decisions.add(key)
        strings(record["checks"], f"{name}.checks")
        for path in strings(record.get("required_evidence", []), f"{name}.required_evidence"):
            verify_path(path)
    for name, item in obj["diagrams"].items():
        if not IDENTIFIER.fullmatch(name) or item.get("kind") not in DIAGRAMS:
            raise DesignError(f"Invalid diagram: {name}")
        diagram_kinds.add(item["kind"])
        strings(item.get("nodes", []), f"{name}.nodes")
    if diagram_kinds != DIAGRAMS:
        raise DesignError("Declare a use-case, sequence, scenario, and activity diagram")
    valid_patterns(obj.get("stack", []))
    technology_rows = obj.get("technologies", [])
    if not isinstance(technology_rows, list):
        raise DesignError("technologies must be a list")
    names = set()
    for item in technology_rows:
        require_record(item, ("name", "version", "source", "processes"), "technology")
        name = text(item["name"], "technology name")
        if name in names:
            raise DesignError(f"Duplicate technology: {name}")
        names.add(name)
        text(item["version"], f"{name} version")
        text(item["source"], f"{name} source")
        if set(strings(item["processes"], f"{name}.processes")) - set(PROCESSES):
            raise DesignError(f"{name} references an unknown process")
    return obj


def artifacts(obj):
    result = {"protocol": {"path": obj["protocol"], "kind": "protocol"}}
    for group in ("processes", "diagrams"):
        for key, value in obj[group].items():
            require_record(value, ("path",), key)
            verify_path(value["path"])
            result[key] = {
                **value,
                "kind": "process" if group == "processes" else value.get("kind"),
            }
    return result


def evidence_snapshot(raw):
    try:
        value = json.loads(raw)
        payload = value["run"]
        if value["schema"] == 1 and digest(payload) == value["digest"]:
            payload = dict(payload)
            payload["source"] = public_url(payload.get("source"))
            return payload
    except (ValueError, TypeError, KeyError, UnicodeError):
        pass
    raise DesignError("Invalid evidence snapshot or digest")


def workspace_id(root):
    return digest({"root": str(Path(root).resolve())})[:16]


def snapshot(tree, strict=False):
    obj = manifest(tree)
    records = {}
    record_paths = {record["path"] for record in artifacts(obj).values()}
    patterns = obj.get("watch", []) + obj.get("stack", [])
    for record in obj["processes"].values():
        patterns += record["code"] + record.get("required_evidence", [])
    watched_paths = [
        path
        for path in tree.files()
        if path not in {MANIFEST, LOCK, DISPOSITIONS}
        and path not in record_paths
        and any(matches(path, pattern) for pattern in patterns)
    ]
    artifact_list = artifacts(obj)
    contents = tree.read_many(
        list(dict.fromkeys([record["path"] for record in artifact_list.values()] + watched_paths))
    )
    for name, record in artifact_list.items():
        path = record["path"]
        content = contents.get(path)
        if strict and content is None:
            raise DesignError(f"Missing artifact {name}: {path}")
        if content is not None:
            source = content.decode("utf-8")
            if strict and record["kind"] == "process":
                headings = {
                    line.removeprefix("## ").strip()
                    for line in source.splitlines()
                    if line.startswith("## ")
                }
                for decision in record["decisions"]:
                    if decision not in headings:
                        raise DesignError(f"{path} is missing decision heading {decision}")
        records[name] = {"path": path, "hash": sha(content) if content is not None else None}
    watched = {}
    for path in watched_paths:
        content = contents.get(path)
        if content is not None:
            watched[path] = sha(content)
    return {"schema": 1, "manifest": sha(tree.read(MANIFEST)), "records": records, "files": watched}


def validate_lock(tree):
    computed = snapshot(tree, strict=True)
    if tree.read(LOCK) != json_bytes(computed):
        raise DesignError("Missing or stale design lock. Run spec lock and commit the result.")
    return computed


def diff_lines(before, after, old, new):
    """The unified diff of one file, as the text it has always been, split into lines.

    Both the diff text and its added/removed counts read this, so the counts
    cannot disagree with the diff they describe. Line endings are kept as
    difflib produced them, so a last line without a newline and a CRLF file
    read exactly as they did before this split into lines.
    """
    first = (
        (before.read(old) or b"").decode(errors="replace").splitlines(keepends=True) if old else []
    )
    second = (
        (after.read(new) or b"").decode(errors="replace").splitlines(keepends=True) if new else []
    )
    text = "".join(difflib.unified_diff(first, second, old or "/dev/null", new or "/dev/null"))
    # Each line keeps the terminator difflib gave it: `\n`, `\r\n`, or none on a
    # last source line that had no newline.
    return text.splitlines(keepends=True)


def line_diff(before, after, old, new):
    return diff_result(before, after, old, new)[0]


def diff_stats(lines):
    """Count added and removed lines in unified-diff output."""
    added = removed = 0
    for line in lines:
        if line.startswith(("+++", "---", "@@")):
            continue
        if line.startswith("+"):
            added += 1
        elif line.startswith("-"):
            removed += 1
    return {"added": added, "removed": removed}


def diff_result(before, after, old, new):
    """Return diff text and counts from one read and one diff computation."""
    lines = diff_lines(before, after, old, new)
    return "".join(lines), diff_stats(lines)


def line_stats(before, after, old, new):
    """Added and removed line counts for one file.

    A `+++`/`---` file header and a `@@` hunk header are not content, so they
    are skipped rather than counted. A new file is all additions, a deleted
    file all removals, and an unchanged file counts nothing.
    """
    return diff_result(before, after, old, new)[1]


def impact(before, after):
    old, new = snapshot(before), snapshot(after)
    left, right = manifest(before), manifest(after)
    records = {}
    for name in sorted(old["records"].keys() | new["records"].keys()):
        a, b = old["records"].get(name), new["records"].get(name)
        available_before = a and a["hash"] is not None
        available_after = b and b["hash"] is not None
        change = "unchanged"
        if not available_before and available_after:
            change = "added"
        elif available_before and not available_after:
            change = "deleted"
        elif available_before and available_after and a["path"] != b["path"]:
            change = "moved"
        elif available_before and available_after and a["hash"] != b["hash"]:
            change = "edited"
        records[name] = {"change": change, "before": a, "after": b}
    paths = [
        path
        for path in sorted(old["files"].keys() | new["files"].keys())
        if old["files"].get(path) != new["files"].get(path)
    ]
    affected = {}
    unmapped = []
    affected_diagrams = {}
    if records["protocol"]["change"] != "unchanged":
        for name in PROCESSES:
            affected[name] = ["research protocol changed"]
    for name in PROCESSES:
        a, b = left["processes"][name], right["processes"][name]
        reasons = affected.setdefault(name, [])
        if a != b or records[name]["change"] != "unchanged":
            reasons.append("process design changed")
        reasons.extend(
            path
            for path in paths
            if any(
                matches(path, pattern)
                for pattern in a["code"]
                + b["code"]
                + a.get("required_evidence", [])
                + b.get("required_evidence", [])
            )
        )
        reasons.extend(
            key
            for key in sorted(set(a["diagrams"] + b["diagrams"]))
            if records[key]["change"] != "unchanged"
            or left["diagrams"].get(key) != right["diagrams"].get(key)
        )
    old_tech = {item["name"]: item for item in left.get("technologies", [])}
    new_tech = {item["name"]: item for item in right.get("technologies", [])}
    for name in sorted(old_tech.keys() | new_tech.keys()):
        a, b = old_tech.get(name, {}), new_tech.get(name, {})
        if a != b:
            for process in set(a.get("processes", []) + b.get("processes", [])):
                affected[process].append(f"technology changed: {name}")
    for path in paths:
        if not any(path in reasons for reasons in affected.values()):
            unmapped.append(path)
    while True:
        changed = False
        for name in PROCESSES:
            for upstream in sorted(
                set(
                    left["processes"][name].get("depends_on", [])
                    + right["processes"][name].get("depends_on", [])
                )
            ):
                reason = f"depends on {upstream}"
                if upstream != name and affected[upstream] and reason not in affected[name]:
                    affected[name].append(reason)
                    changed = True
        if not changed:
            break
    affected = {name: reasons for name, reasons in affected.items() if reasons}
    for name in affected:
        for key in set(left["processes"][name]["diagrams"] + right["processes"][name]["diagrams"]):
            meta = right["diagrams"].get(key) or left["diagrams"][key]
            affected_diagrams[key] = meta.get("nodes", [])
    unlinked_diagrams = []
    for key in sorted(left["diagrams"].keys() | right["diagrams"].keys()):
        if records[key]["change"] != "unchanged" or left["diagrams"].get(key) != right[
            "diagrams"
        ].get(key):
            if key not in affected_diagrams:
                unlinked_diagrams.append(key)
    governance = ("design_lead", "design_backup", "watch", "stack", "technologies")
    if any(left.get(key) != right.get(key) for key in governance) or (
        old["manifest"] != new["manifest"] and not affected
    ):
        unmapped.append(MANIFEST)
    unmapped.extend(unlinked_diagrams)
    report = {
        "schema": 1,
        "base": before.ref,
        "head": after.ref,
        "snapshot": digest(new),
        "records": records,
        "paths": paths,
        "processes": affected,
        "unmapped": unmapped,
        "diagrams": affected_diagrams,
        "decisions": {name: right["processes"][name]["decisions"] for name in affected},
        "checks": {name: right["processes"][name]["checks"] for name in affected},
    }
    # Working-tree and committed reviews of the same content use the same disposition key.
    report["digest"] = digest({key: value for key, value in report.items() if key != "head"})
    return report


def approve(tree, version, expected):
    if not VERSION.fullmatch(version):
        raise DesignError("Use a version such as v0.1.0")
    head = Tree.open(tree.root, "HEAD")
    if head.ref != expected or snapshot(tree, strict=True) != validate_lock(head):
        raise DesignError(
            "The committed revision changed or managed sources have uncommitted edits"
        )
    if tree.read(LOCK) != head.read(LOCK):
        raise DesignError("Commit the lock before approval")
    tag = f"spec/{version}"
    existing = head.git("tag", "--list", tag).decode().strip()
    if existing:
        if Tree.open(tree.root, version).ref != head.ref:
            raise DesignError(f"Checkpoint {version} already pins another commit")
    else:
        head.git("tag", "-a", tag, head.ref, "-m", f"Approved design {version}")
    return {"version": version, "commit": head.ref}


def blame(tree, artifact):
    try:
        source = artifacts(manifest(tree))[artifact]["path"]
    except KeyError as exc:
        raise DesignError(f"Unknown artifact: {artifact}") from exc
    return tree.git("blame", "--line-porcelain", "-M", "-C", tree.ref, "--", source).decode()
