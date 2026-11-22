"""Layered CLI configuration and Git baseline resolution."""

import json
import os
from contextlib import suppress
from pathlib import Path

from . import design

ALLOWED_KEYS = (
    "base",
    "identity",
    "server",
    "board_db",
    "editor",
    "mermaid_editor",
    "color",
)
_ENV_MAP = {
    "base": ("SPEC_BASE",),
    "identity": ("SPEC_BOARD_ACTOR",),
    "server": ("SPEC_SERVER",),
    "board_db": ("SPEC_BOARD_DB",),
    "mermaid_editor": ("SPEC_MERMAID_EDITOR",),
    "editor": ("VISUAL", "EDITOR"),
    "color": ("SPEC_COLOR",),
}
_DEFAULTS = {"color": "auto"}


def local_path(root):
    return Path(root) / ".spec-workbench" / "config.json"


def global_path(env=None):
    env_map = os.environ if env is None else env
    base = env_map.get("XDG_CONFIG_HOME")
    config_home = Path(base) if base else Path.home() / ".config"
    return config_home / "spec-workbench" / "config.json"


def load_file(path):
    target = Path(path)
    if not target.is_file():
        return {}
    try:
        data = json.loads(target.read_bytes())
    except (ValueError, OSError) as exc:
        raise design.DesignError(f"Invalid config file {target}: {exc}") from exc
    if not isinstance(data, dict):
        raise design.DesignError(f"Config file {target} must hold a JSON object")
    clean = {}
    for key, value in data.items():
        if key not in ALLOWED_KEYS or not isinstance(value, str):
            raise design.DesignError(f"Invalid config entry {key!r} in {target}")
        clean[key] = value
    return clean


def load_config(root=None, *, env=None):
    merged = load_file(global_path(env))
    if root is not None:
        merged.update(load_file(local_path(root)))
    return merged


def _validate_entry(key, value):
    if key not in ALLOWED_KEYS:
        raise design.DesignError(
            f"Unknown config key {key!r}; choose from {', '.join(ALLOWED_KEYS)}"
        )
    if not isinstance(value, str) or not value.strip():
        raise design.DesignError(f"Config value for {key} must be nonempty text")
    if key == "color" and value not in {"auto", "always", "never"}:
        raise design.DesignError("Config color must be auto, always, or never")


def get_value_with_source(key, *, root=None, cli_value=None, env=None):
    if key not in ALLOWED_KEYS:
        raise design.DesignError(f"Unknown config key {key!r}")
    if cli_value is not None:
        return cli_value, "flag"
    env_map = os.environ if env is None else env
    for var in _ENV_MAP.get(key, ()):
        val = env_map.get(var)
        if val:
            return val, "env"
    if root is not None:
        local = load_file(local_path(root))
        if key in local:
            return local[key], "local"
    global_cfg = load_file(global_path(env_map))
    if key in global_cfg:
        return global_cfg[key], "global"
    if key in _DEFAULTS:
        return _DEFAULTS[key], "default"
    return None, "unset"


def get_value(key, *, root=None, cli_value=None, env=None):
    value, _source = get_value_with_source(key, root=root, cli_value=cli_value, env=env)
    return value


def set_value(key, value, *, root=None, global_scope=False, env=None):
    _validate_entry(key, value)
    if not global_scope and root is None:
        raise design.DesignError("Local config requires a repository root or --global")
    path = global_path(env) if global_scope else local_path(root)
    data = load_file(path)
    data[key] = value
    path.parent.mkdir(parents=True, exist_ok=True)
    design.atomic_write(path, design.json_bytes(data))
    return {
        "key": key,
        "value": value,
        "scope": "global" if global_scope else "local",
        "path": str(path),
    }


def unset_value(key, *, root=None, global_scope=False, env=None):
    if key not in ALLOWED_KEYS:
        raise design.DesignError(f"Unknown config key {key!r}")
    if not global_scope and root is None:
        raise design.DesignError("Local config requires a repository root or --global")
    path = global_path(env) if global_scope else local_path(root)
    data = load_file(path)
    removed = key in data
    data.pop(key, None)
    if path.exists() or removed:
        path.parent.mkdir(parents=True, exist_ok=True)
        design.atomic_write(path, design.json_bytes(data))
    return {
        "key": key,
        "removed": removed,
        "scope": "global" if global_scope else "local",
        "path": str(path),
    }


def list_entries(*, root=None, global_scope=False, env=None):
    env_map = os.environ if env is None else env
    g_file = global_path(env_map)
    g_data = load_file(g_file)
    if global_scope:
        return {
            "scope": "global",
            "path": str(g_file),
            "entries": [
                {"key": k, "value": v, "source": "global"} for k, v in sorted(g_data.items())
            ],
        }
    l_data = load_file(local_path(root)) if root is not None else {}
    entries = []
    for key in ALLOWED_KEYS:
        if key in l_data:
            entries.append({"key": key, "value": l_data[key], "source": "local"})
        elif key in g_data:
            entries.append({"key": key, "value": g_data[key], "source": "global"})
    return {
        "scope": "effective",
        "path": str(local_path(root)) if root is not None else str(g_file),
        "entries": entries,
    }


def resolve_base(tree, explicit=None, *, env=None):
    if explicit:
        return explicit, "flag"
    configured, source = get_value_with_source("base", root=tree.root, env=env)
    if configured:
        return configured, source
    tags = tree.git("tag", "--list", "spec/v*", "--sort=-version:refname").decode().splitlines()
    if tags:
        return tags[0].removeprefix("spec/"), "tag"
    with suppress(design.DesignError):
        design.Tree.open(tree.root, "HEAD")
        return "HEAD", "head"
    raise design.DesignError("Repository has no commits yet; commit a baseline or pass --from")
