"""Validated declarative mutators for design.yaml process stages."""

import copy

import yaml

from . import design


class _ManifestPreviewTree:
    def __init__(self, inner, manifest_bytes):
        self._inner = inner
        self._manifest_bytes = manifest_bytes

    @property
    def root(self):
        return self._inner.root

    def read(self, name):
        if name == design.MANIFEST:
            return self._manifest_bytes
        return self._inner.read(name)

    def __getattr__(self, item):
        return getattr(self._inner, item)


def _update_list(record, key, additions, removals, process):
    items = list(record.get(key, []))
    for value in removals:
        if value not in items:
            raise design.DesignError(f"{value!r} is not in {process}.{key}")
        items.remove(value)
    for value in additions:
        if value not in items:
            items.append(value)
    if key == "depends_on" and not items and key not in record:
        return
    record[key] = items


def edit_stage(
    tree,
    process,
    *,
    add_code=(),
    rm_code=(),
    add_check=(),
    rm_check=(),
    add_dep=(),
    rm_dep=(),
    add_evidence=(),
    rm_evidence=(),
    add_decision=(),
    rm_decision=(),
    owner=None,
    backup=None,
    relock=False,
):
    cfg = copy.deepcopy(design.manifest(tree))
    if process not in cfg["processes"]:
        raise design.DesignError(f"Unknown process: {process}")
    record = cfg["processes"][process]

    _update_list(record, "code", add_code, rm_code, process)
    _update_list(record, "checks", add_check, rm_check, process)
    _update_list(record, "depends_on", add_dep, rm_dep, process)
    _update_list(record, "required_evidence", add_evidence, rm_evidence, process)
    _update_list(record, "decisions", add_decision, rm_decision, process)

    if owner is not None:
        record["owner"] = owner
    if backup is not None:
        record["backup"] = backup

    encoded = yaml.safe_dump(cfg, sort_keys=False).encode()
    design.manifest(_ManifestPreviewTree(tree, encoded))
    design.atomic_write(tree.path(design.MANIFEST), encoded)

    if relock:
        lock = design.snapshot(tree, strict=True)
        design.atomic_write(tree.path(design.LOCK), design.json_bytes(lock))

    return {"process": process, "record": cfg["processes"][process], "locked": relock}
