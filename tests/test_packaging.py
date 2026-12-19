"""Tests for packaging metadata, bundled web asset resolution, and build hooks."""

from __future__ import annotations

import importlib.metadata
import importlib.util
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import spec_workbench
from spec_workbench import cli, design, server

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_build_hook_class(monkeypatch):
    if importlib.util.find_spec("hatchling") is None:
        from types import ModuleType

        class _BuildHookStub:
            def __init__(self, root, config, build_config, metadata, directory, target_name):
                self._root = root
                self._target_name = target_name

            @property
            def root(self):
                return self._root

            @property
            def target_name(self):
                return self._target_name

        iface_mod = ModuleType("hatchling.builders.hooks.plugin.interface")
        iface_mod.BuildHookInterface = _BuildHookStub
        for name, mod in (
            ("hatchling", ModuleType("hatchling")),
            ("hatchling.builders", ModuleType("hatchling.builders")),
            ("hatchling.builders.hooks", ModuleType("hatchling.builders.hooks")),
            ("hatchling.builders.hooks.plugin", ModuleType("hatchling.builders.hooks.plugin")),
            ("hatchling.builders.hooks.plugin.interface", iface_mod),
        ):
            monkeypatch.setitem(sys.modules, name, mod)

    spec = importlib.util.spec_from_file_location("hatch_build", REPO_ROOT / "hatch_build.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.CustomBuildHook


def test_resolve_web_assets_precedence_and_errors(tmp_path):
    pkg_dir = tmp_path / "site-packages" / "spec_workbench"
    pkg_dir.mkdir(parents=True)

    with pytest.raises(design.DesignError, match="Web workbench assets not found"):
        server.resolve_web_assets(env={}, package_dir=pkg_dir)

    bundled = pkg_dir / "_web_dist"
    bundled.mkdir()
    (bundled / "index.html").write_text("<html>bundled</html>")
    assert server.resolve_web_assets(env={}, package_dir=pkg_dir) == bundled

    checkout_dist = tmp_path / "web" / "dist"
    checkout_dist.mkdir(parents=True)
    (checkout_dist / "index.html").write_text("<html>checkout</html>")
    assert server.resolve_web_assets(env={}, package_dir=pkg_dir) == checkout_dist

    env_dist = tmp_path / "custom-assets"
    env_dist.mkdir()
    (env_dist / "index.html").write_text("<html>override</html>")
    assert (
        server.resolve_web_assets(env={"SPEC_WEB_ASSETS": str(env_dist)}, package_dir=pkg_dir)
        == env_dist
    )

    bad_env = tmp_path / "missing-assets"
    with pytest.raises(design.DesignError, match="SPEC_WEB_ASSETS does not contain index.html"):
        server.resolve_web_assets(env={"SPEC_WEB_ASSETS": str(bad_env)}, package_dir=pkg_dir)


def test_cli_version_flag_and_module_entrypoint(monkeypatch, capsys):
    assert importlib.metadata.version("spec-workbench") == spec_workbench.__version__

    for flag in ("--version", "-V"):
        monkeypatch.setattr(sys, "argv", ["spec", flag])
        with pytest.raises(SystemExit) as exc:
            cli.main()
        assert exc.value.code == 0
        out = capsys.readouterr().out.strip()
        assert out == f"spec {spec_workbench.__version__}"

    proc = subprocess.run(
        [sys.executable, "-m", "spec_workbench", "--version"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert proc.stdout.strip() == f"spec {spec_workbench.__version__}"


def test_doctor_reports_web_assets_status(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setattr(
        server,
        "resolve_web_assets",
        lambda: (_ for _ in ()).throw(design.DesignError("missing assets")),
    )
    monkeypatch.setattr(
        cli.opener, "detect_editor", lambda **_kw: (_ for _ in ()).throw(design.DesignError("none"))
    )

    warn_report = cli.dispatch(cli.parser().parse_args(["--root", str(REPO_ROOT), "doctor"]))
    assert warn_report["ok"] is True
    web_checks = [item for item in warn_report["checks"] if item["name"] == "web_assets"]
    assert len(web_checks) == 1
    assert web_checks[0]["status"] == "warn"
    assert "missing assets" in web_checks[0]["detail"]

    ok_dir = tmp_path / "ok-assets"
    ok_dir.mkdir()
    (ok_dir / "index.html").write_text("<html>ok</html>")
    monkeypatch.setattr(server, "resolve_web_assets", lambda: ok_dir)

    pass_report = cli.dispatch(cli.parser().parse_args(["--root", str(REPO_ROOT), "doctor"]))
    assert pass_report["ok"] is True
    pass_web = [item for item in pass_report["checks"] if item["name"] == "web_assets"]
    assert pass_web == [{"name": "web_assets", "status": "pass", "detail": str(ok_dir)}]


def test_hatch_build_rebuilds_assets_even_when_dist_exists(tmp_path, monkeypatch):
    hook_cls = _load_build_hook_class(monkeypatch)
    web = tmp_path / "web"
    (web / "dist").mkdir(parents=True)
    (web / "node_modules").mkdir()
    (web / "package.json").write_text("{}")
    (web / "dist" / "index.html").write_text("stale")
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)

    monkeypatch.setattr("subprocess.run", fake_run)
    hook = hook_cls(str(tmp_path), {}, SimpleNamespace(), None, "", "wheel")
    data = {}
    hook.initialize("standard", data)
    assert any(
        Path(command[0]).name == "npm" and command[1:] == ["run", "build"] for command in calls
    )
    assert str(web / "dist") in data["force_include"]


def test_hatch_build_hook_web_asset_bundling(tmp_path, monkeypatch):
    hook_cls = _load_build_hook_class(monkeypatch)
    web_dist = tmp_path / "web" / "dist"
    web_dist.mkdir(parents=True)
    (web_dist / "index.html").write_text("<html>built</html>")

    def make_hook(root_dir, target_name):
        return hook_cls(str(root_dir), {}, SimpleNamespace(), None, "", target_name)

    # Editable installs skip asset bundling
    editable_data = {}
    make_hook(tmp_path, "wheel").initialize("editable", editable_data)
    assert "force_include" not in editable_data

    # SPEC_SKIP_WEB_BUILD=1 skips bundling even when web/dist exists
    monkeypatch.setenv("SPEC_SKIP_WEB_BUILD", "1")
    skipped_data = {}
    make_hook(tmp_path, "wheel").initialize("standard", skipped_data)
    assert "force_include" not in skipped_data
    monkeypatch.delenv("SPEC_SKIP_WEB_BUILD")

    # sdist and wheel map prebuilt web/dist appropriately
    sdist_data = {}
    make_hook(tmp_path, "sdist").initialize("standard", sdist_data)
    assert sdist_data["force_include"] == {str(web_dist): "web/dist"}

    wheel_data = {}
    make_hook(tmp_path, "wheel").initialize("standard", wheel_data)
    assert wheel_data["force_include"] == {str(web_dist): "spec_workbench/_web_dist"}

    # Missing web/ source silently skips by default, raises when SPEC_REQUIRE_WEB_ASSETS=1
    bare_root = tmp_path / "bare"
    bare_root.mkdir()
    bare_hook = make_hook(bare_root, "wheel")
    bare_data = {}
    bare_hook.initialize("standard", bare_data)
    assert "force_include" not in bare_data

    monkeypatch.setenv("SPEC_REQUIRE_WEB_ASSETS", "1")
    with pytest.raises(RuntimeError, match="Web workbench assets missing"):
        bare_hook.initialize("standard", {})
