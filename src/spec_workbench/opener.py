"""Detect display environment and launch Mermaid-capable or terminal editors."""

import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from . import config, design

GUI_MERMAID_EDITORS = (
    "code",
    "cursor",
    "codium",
    "antigravity",
    "zed",
    "typora",
    "marktext",
    "kate",
)
TERMINAL_EDITORS = ("nvim", "vim", "nano")


def has_display(*, env=None, platform=None):
    env_map = os.environ if env is None else env
    plat = sys.platform if platform is None else platform
    if plat.startswith("linux"):
        return bool(env_map.get("DISPLAY") or env_map.get("WAYLAND_DISPLAY"))
    return plat == "darwin" or plat.startswith("win")


def _parse_configured(raw, label, *, which):
    parts = shlex.split(raw)
    if not parts or not which(parts[0]):
        raise design.DesignError(f"Configured {label} was not found: {raw}")
    return parts


def detect_editor(*, mermaid=True, root=None, env=None, platform=None, which=shutil.which):
    env_map = os.environ if env is None else env
    plat = sys.platform if platform is None else platform
    display = has_display(env=env_map, platform=plat)

    if mermaid:
        configured = config.get_value("mermaid_editor", root=root, env=env_map)
        if configured:
            parts = _parse_configured(configured, "Mermaid editor", which=which)
            name = Path(parts[0]).name
            mode = "terminal" if (not display or name in TERMINAL_EDITORS) else "gui"
            return parts, mode

    text_cfg = config.get_value("editor", root=root, env=env_map)
    if not mermaid and text_cfg and not display:
        return _parse_configured(text_cfg, "editor", which=which), "terminal"

    if display:
        for candidate in GUI_MERMAID_EDITORS:
            if which(candidate):
                return [candidate], "gui"
        if plat == "darwin" and which("open"):
            return ["open"], "gui"
        if plat.startswith("linux") and which("xdg-open"):
            return ["xdg-open"], "gui"
        if plat.startswith("win"):
            return ["cmd", "/c", "start", ""], "gui"

    if text_cfg:
        return _parse_configured(text_cfg, "editor", which=which), "terminal"

    for candidate in TERMINAL_EDITORS:
        if which(candidate):
            return [candidate], "terminal"

    raise design.DesignError(
        "No Mermaid or terminal editor found; set SPEC_MERMAID_EDITOR, VISUAL, or EDITOR"
    )


def detect_text_editor(*, root=None, env=None, which=shutil.which):
    env_map = os.environ if env is None else env
    configured = config.get_value("editor", root=root, env=env_map)
    if configured:
        return _parse_configured(configured, "editor", which=which)
    for candidate in TERMINAL_EDITORS:
        if which(candidate):
            return [candidate]
    raise design.DesignError("No text editor found; set VISUAL or EDITOR")


def open_path(
    path,
    *,
    mermaid=None,
    root=None,
    wait=False,
    env=None,
    platform=None,
    which=shutil.which,
    runner=None,
):
    target = Path(path)
    is_mermaid = (target.suffix == ".mmd") if mermaid is None else mermaid
    env_map = os.environ if env is None else env
    plat = sys.platform if platform is None else platform
    cmd, mode = detect_editor(
        mermaid=is_mermaid,
        root=root,
        env=env_map,
        platform=plat,
        which=which,
    )
    argv = [*cmd, str(target)]
    display = has_display(env=env_map, platform=plat)
    if runner is not None:
        runner(argv, mode, wait)
    elif mode == "terminal" or wait:
        subprocess.run(argv, check=False)
    else:
        subprocess.Popen(
            argv,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    return {
        "path": str(target),
        "command": argv,
        "mode": mode,
        "display": display,
        "launched": True,
    }
